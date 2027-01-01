#!/usr/bin/env python3
"""Exercise the inherited live socket directly, independent of the watcher."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Graph, Source, link, module

RERUN = 0xffffffff
INSPECT = 0xfffffffe
UPDATE = 0xfffffffd
STOP = bytes(12)


def rerun(data=None, path=b"", line=0):
    length = RERUN if data is None else len(data)
    return (struct.pack("!III", RERUN, len(path), line) + path +
            struct.pack("!I", length) + (data or b""))


def state_packet(body, *, write=False, argv=None):
    header = struct.pack("!III", UPDATE if write else INSPECT, 0, 0)
    if write:
        header += struct.pack("!I", RERUN if argv is None else len(argv)) + (argv or b"")
    return header + struct.pack("!I", len(body)) + body


def name(raw):
    return struct.pack("!H", len(raw)) + raw


def records(*items):
    return struct.pack("!I", len(items)) + b"".join(items)


def compile_image(args, source, program):
    if isinstance(program, bytes):
        source.write_bytes(program)
    else:
        source.write_text(program)
    image = source.with_suffix(".nil")
    subprocess.run([args.compiler, "-q", "--debug-info", "--no-bundle",
                    "--emit-binary-nil", "-I", ROOT / "nilstd/src",
                    source, "-o", image], cwd=source.parent,
                   check=True, timeout=30)
    return image


@contextmanager
def session(args, image, expected, startup=STOP, *, stop=STOP, flags=()):
    parent, child = socket.socketpair()
    with parent, child, parent.makefile("rb") as events:
        parent.settimeout(15)
        with subprocess.Popen([args.interpreter, *flags, "--live-fd", str(child.fileno()),
                               image, "--", "original"], cwd=image.parent,
                              pass_fds=(child.fileno(),), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as vm:
            child.close()

            def event(name, run=1, generation=1):
                line = events.readline()
                assert line, (name, run, generation, vm.poll())
                e = json.loads(line)
                assert e["event"] in ((name,) if isinstance(name, str) else name), e
                assert (e["run"], e["generation"], e["pid"]) == (run, generation, vm.pid), e
                return e

            try:
                parent.sendall(startup)
                yield parent.sendall, event
                if stop:
                    parent.sendall(stop)
                out, err = vm.communicate(timeout=10)
                assert (vm.returncode, out) == (0, expected), (out, err)
            finally:
                if vm.poll() is None:
                    vm.kill()


ORDINARY = """import nil.std.system.*
let mut count: i32 = 0
fn main() -> i32
    count = count + 1
    let iteration: i32 = count
    println(iteration)
    println(hotreload.version())
    println(hotreload.run())
    println(arg_count())
    if arg_count() <= 3 then
        let mut i: i64 = 0
        while i < arg_count()
            println(arg(i))
            i = i + 1
        end while
    end if
    return 0
end fn
"""


def ordinary(args, root):
    source = root / "arguments.ny"
    image = compile_image(args, source, ORDINARY)
    path = os.fsencode(source)
    startup = struct.pack("!III", 0, len(path), 6) + path
    raw = b"\0one two\0--$x\xff\0"
    # Each group prints the persistent count, generation, run, argc and args.
    expected = (b"1\n1\n1\n1\noriginal\n"
                b"2\n1\n2\n1\noriginal\n"
                b"3\n1\n3\n3\n\none two\n--$x\xff\n"
                b"13\n2\n1\n3\n\none two\n--$x\xff\n"
                b"23\n2\n2\n0\n"
                b"33\n2\n3\n256\n")
    with session(args, image, expected, startup) as (send, event):
        assert not event("ready")["cooperative"]
        assert event("probe")["locals"]["iteration"] == 1
        assert event("waiting")["exitCode"] == 0

        # Invalid bounded requests leave arguments, generation and run intact.
        for packet in (rerun(b"bad\0missing"), rerun(b"\0" * 257), rerun(b"", path, 0)):
            send(packet)
            event("rejected")
        send(rerun(None, path, 6))
        assert not event("rerun", 2)["cooperative"]
        assert event("probe", 2)["locals"]["iteration"] == 2
        event("waiting", 2)
        send(rerun(raw))
        event("rerun", 3)
        event("waiting", 3)  # (0, 0) disabled the previous probe.

        # An edit starts run 1 of a new generation, retaining globals and args.
        updated = compile_image(args, source, ORDINARY.replace("count + 1", "count + 10"))
        data = updated.read_bytes()
        send(struct.pack("!III", len(data), 0, 0) + data)
        event("applied", 1, 2)
        event("waiting", 1, 2)
        send(rerun(b""))
        event("rerun", 2, 2)
        event("waiting", 2, 2)
        send(rerun(b"x" * (65536 - 256) + b"\0" * 256))
        event("rerun", 3, 2)
        event("waiting", 3, 2)

    # A length beyond the bound is terminal. Never wait for its missing body.
    with session(args, image, b"10\n1\n1\n1\noriginal\n", stop=None) as (send, event):
        event("ready")
        event("waiting")
        send(struct.pack("!IIII", RERUN, 0, 0, 65537))
        event("rejected")


def probe_stream(args, root):
    stream = "--live-probe-stream"
    hits = "--live-probe-hits"
    for flags in ((stream,), (stream, stream), (stream, hits, "1"), (hits, "128", stream),
                  (hits, "65536"), (hits, "2", hits, "3")):
        result = subprocess.run([args.interpreter, *flags], cwd=root, capture_output=True, timeout=10)
        assert result.returncode == 1 and b"--live-probe" in result.stderr, (flags, result)
        assert (b"requires --live-fd" in result.stderr) == (flags == (stream,)), result

    source = root / "stream.ny"
    program = """fn main() -> i32
    let mut i: i32 = 0
    while i < 65539
        i = i + 1
    end while
    return 0
end fn
"""
    image = compile_image(args, source, program)
    path = os.fsencode(source)
    startup = struct.pack("!III", 0, len(path), 4) + path
    with session(args, image, b"", startup, flags=(stream,)) as (send, event):
        ready = event("ready")
        assert ready["probe_stream"] is True and "probe_hits" not in ready and "probe_caller" not in ready
        assert "caller_depth" not in ready

        def check(generation, count, run=1):
            pc = None
            for number in range(1, min(count, 65536) + 1):
                hit = event("probe", run, generation)
                if number == 1:
                    pc = hit["pc"]
                    assert "caller" not in hit and "ancestors" not in hit
                assert (hit["hit"], hit["pc"], hit["line"], hit["locals"]["i"]) == (
                    number, pc, 4, number - 1), hit
            assert event("waiting", run, generation)["probe_count"] == count

        # The host must be able to detect a partial stream even on overflow.
        check(1, 65539)
        send(rerun())
        event("rerun", 2)
        assert event("waiting", 2)["probe_count"] == 0
        data = compile_image(args, source, program.replace("65539", "130")).read_bytes()
        send(struct.pack("!III", len(data), len(path), 4) + path + data)
        event("applied", 1, 2)
        check(2, 130)
        send(rerun(path=path, line=4))
        event("rerun", 2, 2)
        check(2, 130, run=2)

    # Explicit sample mode and legacy launches retain their original wire formats.
    for flags in ((), (hits, "1"), (hits, "2")):
        with session(args, image, b"", startup, flags=flags) as (_, event):
            ready = event("ready")
            assert "probe_stream" not in ready
            if flags == (hits, "2"):
                assert ready["probe_hits"] == 2
                assert [event("probe")["hit"] for _ in range(2)] == [1, 2]
                assert event("waiting")["probe_count"] == 130
            else:
                assert "probe_hits" not in ready and "hit" not in event("probe")
                assert "probe_count" not in event("waiting")


def probe_caller(args, root):
    caller = "--live-probe-caller"
    stream = "--live-probe-stream"
    depth = "--live-caller-depth"
    for flags in ((caller,), (caller, "--live-probe-hits", "2"), (caller, stream, caller),
                  (stream, caller), (caller, depth, "3"), (stream, caller, depth, "3")):
        proc = subprocess.run([args.interpreter, *flags], cwd=root, capture_output=True, timeout=10)
        assert proc.returncode == 1 and b"--live-probe" in proc.stderr, (flags, proc)
    for flags in ((depth,), (stream, depth, "2"), (caller, depth, "2", depth, "8"),
                  *((stream, caller, depth, value) for value in ("1", "0", "-1", "9", "2x", "2.0"))):
        proc = subprocess.run([args.interpreter, *flags], cwd=root, capture_output=True, timeout=10)
        assert proc.returncode == 1 and b"--live-caller-depth" in proc.stderr, (flags, proc)
    flags = (caller, stream)
    assembler = Path(args.assembler).resolve() if args.assembler else args.compiler.with_name("nilassembler")

    # Two direct graph calls reach the same callee PC from different nodes.
    # An extra activation distinguishes the immediate caller from the root.
    leaf = Graph("leaf", ["n"])
    value = leaf.args[0] + 1
    leaf.ret(value)
    pair = Graph("pair", ["a", "b"])
    calls = [pair.call("leaf", arg) for arg in pair.args]
    pair.ret(calls[0] + calls[1])
    main = Graph()
    outer = main.call("pair", 3, 5)
    main.print(outer)
    main.ret(0)
    graph = root / "nested.hvb"
    image = compile_image(args, graph, module("nested") + bytes(leaf) + bytes(pair) + bytes(main))
    source = Source(graph, assembler=assembler)
    path = os.fsencode(graph)
    line = source.node("leaf", value.id)["offset"] + 1
    start = struct.pack("!III", 0, len(path), line) + path
    for nested in (False, True):
        mode = (*flags, depth, "2") if nested else flags
        with session(args, image, b"10\n10\n", start, flags=mode) as (send, event):
            ready = event("ready")
            assert ready["probe_caller"] is True and "probe_arithmetic" not in ready
            if nested:
                assert ready["caller_depth"] == 2
            else:
                assert "caller_depth" not in ready
            for call in calls:
                hit = event("probe")
                assert "caller_numbers" not in hit
                assert hit["caller"] == {
                    "file": str(graph), "line": source.node("pair", call.id)["offset"] + 1}
                if nested:
                    assert hit["ancestors"] == [
                        {"file": str(graph), "line": source.node("main", outer.id)["offset"] + 1}]
                else:
                    assert "ancestors" not in hit
            assert event("waiting")["probe_count"] == 2
            send(rerun(path=path, line=source.nodes("main")[0]["offset"] + 1))
            event("rerun", 2)
            root_hit = event("probe", 2)
            assert root_hit["caller"] is None
            if nested:
                assert root_hit["ancestors"] == []
            assert event("waiting", 2)["probe_count"] == 1

    # The Ny call crosses a module boundary. A reload moves its line.
    examples = ROOT / "hive/samples/host"
    graph = root / "accumulator.hvb"
    graph.write_bytes((examples / graph.name).read_bytes())
    path = os.fsencode(graph)
    line = Source(graph, assembler=assembler).node("advance", 6)["offset"] + 1
    entry = root / "main.ny"
    program = (examples / entry.name).read_text().replace("fn main()", "fn step()")
    program += "\nfn main() -> i32\n    return step()\nend fn\n"
    image = compile_image(args, entry, program)
    start = struct.pack("!III", 0, len(path), line) + path
    with session(args, image, b"6\n12\n", start, flags=(*flags, depth, "3", "--live-probe-arithmetic")) as (send, event):
        assert event("ready")["caller_depth"] == 3
        hit = event("probe")
        assert hit["caller"] == {"file": str(entry), "line": 6}
        assert hit["ancestors"] == [{"file": str(entry), "line": 12}]
        assert hit["caller_numbers"] == [{}]  # No Ny bindings on the graph arithmetic channel.
        assert event("waiting")["probe_count"] == 1
        data = compile_image(args, entry, "\n" + program).read_bytes()
        send(struct.pack("!III", len(data), len(path), line) + path + data)
        event("applied", 1, 2)
        hit = event("probe", 1, 2)
        assert hit["caller"] == {"file": str(entry), "line": 7}
        assert hit["ancestors"] == [{"file": str(entry), "line": 13}]
        assert hit["caller_numbers"] == [{}]
        assert event("waiting", 1, 2)["probe_count"] == 1

    # Never attribute a callback to its nearest direct ancestor or reuse
    # the preceding visit's location when the inspection bound is exceeded.
    entry = root / "boundary.ny"
    program = """fn leaf(n: i32) -> i32
    return n + 1
end fn
fn down(depth: i32) -> i32
    if depth == 0 then
        return leaf(1)
    end if
    return down(depth - 1)
end fn
fn invoke(cb: fn(i32) -> i32) -> i32
    return cb(1)
end fn
fn main() -> i32
    println(down(0))
    println(invoke(leaf))
    println(down(66))
    println(invoke(down))
    println(down(10))
    println(down(2))
    return 0
end fn
"""
    image = compile_image(args, entry, program)
    path = os.fsencode(entry)
    start = struct.pack("!III", 0, len(path), 2) + path

    def location(line):
        return {"file": str(entry), "line": line}

    for limit in (2, 8):
        with session(args, image, b"2\n" * 6, start, flags=(*flags, depth, str(limit))) as (_, event):
            ready = event("ready")
            assert ready["probe_caller"] is True and ready["caller_depth"] == limit
            # invoke(down) reaches leaf via one recursive down call. The
            # indirect call to down terminates the chain before main.
            for direct, lines in ((6, [14]), (None, []), (None, []), (6, [8]),
                                  (6, [8] * (limit - 1)), (6, [8, 8, 19][:limit - 1])):
                hit = event("probe")
                assert hit["caller"] == (location(direct) if direct else None), hit
                assert hit["ancestors"] == [location(line) for line in lines], hit
            assert event("waiting")["probe_count"] == 6


def probe_arithmetic(args, root):
    arithmetic = "--live-probe-arithmetic"
    flags = ("--live-probe-stream", "--live-probe-caller")
    depth = "--live-caller-depth"
    for bad in ((arithmetic,), (*flags, arithmetic), (*flags, depth, "2", arithmetic, arithmetic)):
        proc = subprocess.run([args.interpreter, *bad], cwd=root, capture_output=True, timeout=10)
        assert proc.returncode == 1 and b"--live-probe-arithmetic" in proc.stderr, (bad, proc)

    # main -> wrap -> calc -> leaf. Each level has different operands. The
    # saved CALL is in the next activation, while its operands live in the
    # suspended caller. Two visits must see fresh values at both levels.
    leaf = Graph("leaf", [("y", "i64")], result="i64")
    total = leaf.args[0] + 1
    leaf.ret(total)
    calc = Graph("calc", ["x", ("y", "i64"), ("flag", "bool"), ("ratio", "f64"),
                          ("msg", "text"), "a" * 129], result="i64")
    x, y = calc.args[:2]
    off = calc(4)
    shifted = x + off
    result = y + shifted
    calc.ret(calc.call("leaf", result))
    wrap = Graph("wrap", ["start"], result="i64")
    n = wrap.args[0] + 2
    wrap.ret(wrap.call("calc", n, 7000000000, True, 2.0, "private", 13))
    main = Graph()
    main.print(main.call("wrap", 1))
    main.print(main.call("wrap", 9))
    main.ret(0)
    graph = root / "numbers.hvb"
    image = compile_image(args, graph, module("numbers") + bytes(leaf) + bytes(calc) + bytes(wrap) + bytes(main))
    assembler = Path(args.assembler).resolve() if args.assembler else args.compiler.with_name("nilassembler")
    source = Source(graph, assembler=assembler)
    path = os.fsencode(graph)
    line = source.node("leaf", total.id)["offset"] + 1
    start = struct.pack("!III", 0, len(path), line) + path
    for limit in (2, 3):
        mode = (*flags, depth, str(limit), arithmetic)
        with session(args, image, b"7000000008\n7000000016\n" * 2, start, flags=mode) as (send, event):
            ready = event("ready")
            assert ready["probe_arithmetic"] is True and "probe_returns" not in ready
            for value in (1, 9):
                hit = event("probe")
                assert "caller_returns" not in hit
                numbers = hit["caller_numbers"]
                assert len(numbers) == len(hit["ancestors"]) == limit - 1
                assert numbers[0] == {"x": value + 2, "y": 7000000000, "ratio": 2.0,
                                      f"__hvb_{off.id}": 4, f"__hvb_{shifted.id}": value + 6,
                                      f"__hvb_{result.id}": 7000000006 + value}, hit
                assert type(numbers[0]["ratio"]) is float
                assert numbers[0][f"__hvb_{result.id}"] == hit["locals"]["y"]
                if limit == 3:
                    assert numbers[1]["start"] == value and numbers[1][f"__hvb_{n.id}"] == value + 2
                    assert "private" not in json.dumps(numbers)
            assert event("waiting")["probe_count"] == 2
            send(rerun(path=path, line=source.nodes("main")[0]["offset"] + 1))
            event("rerun", 2)
            assert event("probe", 2)["caller_numbers"] == []
            assert event("waiting", 2)["probe_count"] == 1

    # Bound the per-site evidence even when all intermediate literals are numeric.
    wide = Graph("wide", result="i64")
    for i in range(70):
        wide(i)
    wide.ret(wide.call("leaf", 10))
    main = Graph()
    main.print(main.call("wide"))
    main.ret(0)
    image = compile_image(args, graph, module("numbers") + bytes(leaf) + bytes(wide) + bytes(main))
    with session(args, image, b"11\n", start, flags=(*flags, depth, "8", arithmetic)) as (_, event):
        assert event("ready")["probe_arithmetic"] is True
        numbers, = event("probe")["caller_numbers"]
        assert len(numbers) == 64
        assert event("waiting")["probe_count"] == 1


def probe_returns(args, root):
    option = "--live-probe-returns"
    flags = ("--live-probe-stream", "--live-probe-caller", "--live-caller-depth", "3")
    mode = (*flags, "--live-probe-arithmetic", option)
    for bad in ((option,), (*flags, option), (*mode, option)):
        proc = subprocess.run([args.interpreter, *bad], cwd=root, capture_output=True, timeout=10)
        assert proc.returncode == 1 and option.encode() in proc.stderr, (bad, proc)

    # The same static call returns repeatedly within one activation. Probe a
    # different call first in each activation so stale results cannot hide.
    leaf = Graph("leaf", ["n"])
    total = leaf.args[0] + 1
    leaf.ret(total)
    helper = Graph("helper", ["x", ("label", "text")])
    shifted = helper.args[0] + 2
    helper.ret(shifted)
    middle = Graph("middle", ["y"])
    first_leaf = middle.call("leaf", middle.args[0])
    cursor = middle.cell(0)
    repeated = []

    def step():
        i = cursor.read()
        middle.break_if(i >= 2)
        value = middle.call("helper", middle.args[0] + i, "private")
        repeated.append(value.id)
        middle.call("leaf", value)
        cursor.store(i + 1)

    middle.loop(step)
    middle.ret(0)
    outer = Graph("outer", ["start"])
    initial = outer.call("helper", outer.args[0], "private")
    outer.ret(outer.call("middle", initial))
    main = Graph()
    main.call("outer", 1)
    main.call("outer", 11)
    main.ret(0)
    graph = root / "returns.hvb"
    image = compile_image(args, graph, module("returns") + b"".join(map(bytes, (leaf, helper, middle, outer, main))))
    assembler = Path(args.assembler).resolve() if args.assembler else args.compiler.with_name("nilassembler")
    source = Source(graph, assembler=assembler)
    path = os.fsencode(graph)
    line = source.node("leaf", total.id)["offset"] + 1
    start = struct.pack("!III", 0, len(path), line) + path

    def record(function, call_id, x):
        return dict(line=source.node(function, call_id)["offset"] + 1, file=str(graph),
                    return_line=source.nodes("helper")[-1]["offset"] + 1, value=x + 2,
                    numbers={"x": x, "__hvb_3": 2, f"__hvb_{shifted.id}": x + 2})

    with session(args, image, b"", start, flags=mode) as (send, event):
        assert event("ready")["probe_returns"] is True
        for run, generation in ((1, 1), (2, 1), (1, 2)):
            if run == 2:
                send(rerun(path=path, line=line))
                event("rerun", run, generation)
            elif generation == 2:
                data = image.read_bytes()
                send(struct.pack("!III", len(data), len(path), line) + path + data)
                event("applied", run, generation)
            for x in (1, 11):
                parent = record("outer", initial.id, x)
                fresh = event("probe", run, generation)
                assert fresh["caller_returns"] == [[], [parent]], fresh
                prior = dict(line=source.node("middle", first_leaf.id)["offset"] + 1, file=str(graph),
                             return_line=source.nodes("leaf")[-1]["offset"] + 1, value=x + 3,
                             numbers={"n": x + 2, "__hvb_2": 1, "__hvb_3": x + 3})
                for i in (0, 1):
                    hit = event("probe", run, generation)
                    row = record("middle", repeated[0], x + 2 + i)
                    assert hit["caller_returns"] == [[row, prior], [parent]], hit
                    assert hit["locals"]["n"] == row["value"]
            assert event("waiting", run, generation)["probe_count"] == 6

    # Each frame keeps the eight newest observable calls. A returned bool
    # has integer storage but is not arithmetic evidence. A whole-valued
    # double must keep its type. A large helper exposes at most 32 locals.
    wide = Graph("wide", [("d", "f64")], result="f64")
    for i in range(36):
        wide(i)
    wide.ret(wide.args[0])
    flag = Graph("flag", result="bool")
    flag.ret(True)
    relay = Graph("relay")
    calls = [relay.call("wide", float(i)) for i in range(10)]
    relay.call("flag")
    relay.ret(relay.call("leaf", 3))
    main = Graph()
    main.call("relay")
    main.ret(0)
    image = compile_image(args, graph, module("returns") + b"".join(map(bytes, (leaf, wide, flag, relay, main))))
    source = Source(graph, assembler=assembler)
    with session(args, image, b"", start, flags=mode) as (_, event):
        event("ready")
        row, = event("probe")["caller_returns"]
        assert [r["line"] for r in row] == [source.node("relay", c.id)["offset"] + 1 for c in calls[:1:-1]]
        for r, value in zip(row, range(9, 1, -1)):
            assert len(r["numbers"]) == 32 and type(r["value"]) is float
            assert r["value"] == value
        assert event("waiting")["probe_count"] == 1


    # Seven intermediate activations could supply 56 large records. Keep
    # each row aligned even if the shared serialized budget runs out.
    large = Graph("large", [f"arg{i}_" + "z" * 112 for i in range(32)])
    large.ret(large.args[0])
    wrappers = []
    for i in range(7):
        frame = Graph(f"layer{i}")
        for n in range(8):
            frame.call("large", *([frame(n)] * 32))
        frame.ret(frame.call(f"layer{i - 1}") if i else frame.call("leaf", 2))
        wrappers.append(frame)
    main = Graph()
    main.call("layer6")
    main.ret(0)
    image = compile_image(args, graph, module("returns") + b"".join(map(bytes, (leaf, large, *wrappers, main))))
    deep = (*flags[:-1], "8", "--live-probe-arithmetic", option)
    with session(args, image, b"", start, flags=deep) as (_, event):
        event("ready")
        rows = event("probe")["caller_returns"]
        assert len(rows) == 7 and len(rows[0]) == 8 and not rows[-1]
        assert len(json.dumps(rows, separators=(",", ":"), ensure_ascii=False).encode()) <= 128 * 1024
        assert event("waiting")["probe_count"] == 1

    # A combined return tree from two suspended callers can exceed the
    # shared 128 KiB limit. Keep the immediate sites from both callers.
    branch = Graph("family", ["x"])
    large_calls = [branch.call("large", *([branch.args[0]] * 32)) for _ in range(8)]
    branch.ret(large_calls[0])
    wrappers = []
    for i in range(2):
        frame = Graph(f"owner{i}")
        for n in range(8):
            frame.call("family", n)
        frame.ret(frame.call("owner0") if i else frame.call("leaf", 2))
        wrappers.append(frame)
    main = Graph()
    main.call("owner1")
    main.ret(0)
    image = compile_image(args, graph, module("returns") + b"".join(map(bytes, (leaf, large, branch, *wrappers, main))))
    with session(args, image, b"", start, flags=(*mode, "--live-return-depth", "2")) as (_, event):
        event("ready")
        rows = event("probe")["caller_returns"]
        assert [len(row) for row in rows] == [8, 8]
        assert 0 < sum(len(r["children"]) for row in rows for r in row) < 48
        assert len(json.dumps(rows, separators=(",", ":"), ensure_ascii=False).encode()) <= 128 * 1024
        assert event("waiting")["probe_count"] == 1


def probe_return_chains(args, root):
    depth = "--live-return-depth"
    mode = ("--live-probe-stream", "--live-probe-caller", "--live-caller-depth", "2",
            "--live-probe-arithmetic", "--live-probe-returns")
    for bad in ((*mode[:-1], depth, "2"), (*mode, depth), (*mode, depth, "1"),
                (*mode, depth, "9"), (*mode, depth, "3x"), (*mode, depth, "2", depth, "3")):
        proc = subprocess.run([args.interpreter, *bad], cwd=root, capture_output=True, timeout=10)
        assert proc.returncode == 1 and depth.encode() in proc.stderr, (bad, proc)

    # Two calls to the same function own different child records. The child
    # CALL belongs to the parent's module even when its caller is elsewhere.
    leaf = Graph("leaf", ["n"])
    total = leaf.args[0] + 1
    leaf.ret(total)
    inner = Graph("inner", ["n"])
    inner.ret(inner.args[0] + 1)
    pair = Graph("pair", ["x"], public=True)
    low = pair.call("inner", pair.args[0])
    high = pair.call("inner", pair.args[0] + 100)
    pair.ret(low + high)
    helpers = root / "helpers.hvb"
    helpers.write_bytes(module("helpers") + bytes(inner) + bytes(pair))
    relay = Graph("relay", ["x"])
    left = relay.call("helpers::pair", relay.args[0])
    right = relay.call("helpers::pair", relay.args[0] + 5)
    relay.ret(relay.call("leaf", left))
    main = Graph()
    main.call("relay", 7)
    main.call("relay", 19)
    main.ret(0)
    graph = root / "chains.hvb"
    image = compile_image(args, graph, module("chains") + link("helpers") + bytes(leaf) + bytes(relay) + bytes(main))
    assembler = Path(args.assembler).resolve() if args.assembler else args.compiler.with_name("nilassembler")

    def startup(snapshot):
        path = os.fsencode(graph)
        line = snapshot.node("leaf", total.id)["offset"] + 1
        return struct.pack("!III", 0, len(path), line) + path

    source, child = Source(graph, assembler=assembler), Source(helpers, assembler=assembler)
    start = startup(source)
    for limit in (1, 2, 8):
        flags = mode if limit == 1 else (*mode, depth, str(limit))
        with session(args, image, b"", start, flags=flags) as (_, event):
            ready = event("ready")
            if limit == 1:
                assert "return_depth" not in ready
            else:
                assert ready["return_depth"] == limit and ready["caller_depth"] == 2
            for x in (7, 19):
                row, = event("probe")["caller_returns"]
                assert len(row) == 2
                for item, call, value in zip(row, (right, left), (x + 5, x)):
                    assert item["line"] == source.node("relay", call.id)["offset"] + 1
                    assert item["file"] == str(helpers) and item["value"] == 2 * value + 102
                    assert item["return_line"] == child.nodes("pair")[-1]["offset"] + 1
                    if limit == 1:
                        assert "children" not in item
                        continue
                    recent, earlier = item["children"]
                    for result, site, n in ((recent, high, value + 100), (earlier, low, value)):
                        assert result["line"] == child.node("pair", site.id)["offset"] + 1
                        assert result["file"] == str(helpers) and result["children"] == []
                        assert result["return_line"] == child.nodes("inner")[-1]["offset"] + 1
                        assert result["numbers"]["n"] == n and result["value"] == n + 1
            assert event("waiting")["probe_count"] == 2

    # The depth cap counts completed calls independently of the two live
    # callers. Drop the tail of a longer chain, keeping its verified prefix.
    layers = []
    for i in range(9):
        layer = Graph(f"layer{i}", ["n"])
        n, = layer.args
        layer.ret(layer.call(f"layer{i - 1}", n + 1) if i else n)
        layers.append(layer)
    relay = Graph("relay", ["x"])
    relay.ret(relay.call("leaf", relay.call("layer8", relay.args[0])))
    image = compile_image(args, graph, module("chains") + b"".join(map(bytes, (leaf, *layers, relay, main))))
    start = startup(Source(graph, assembler=assembler))
    for limit in (2, 8):
        with session(args, image, b"", start, flags=(*mode, depth, str(limit))) as (_, event):
            assert event("ready")["return_depth"] == limit
            for x in (7, 19):
                row, = event("probe")["caller_returns"]
                for i in range(limit):
                    item, = row
                    assert item["numbers"]["n"] == x + i and item["value"] == x + 8
                    row = item["children"]
                assert row == []
            assert event("waiting")["probe_count"] == 2

    # Eight immediate observations and eight children each exceed 32
    # records. All roots survive, followed by the newest three families.
    wide = Graph("wide", ["x"])
    nested = [wide.call("inner", wide.args[0] + i) for i in range(8)]
    wide.ret(nested[0])
    relay = Graph("relay", ["x"])
    direct = [relay.call("wide", relay.args[0] + i * 10) for i in range(8)]
    relay.ret(relay.call("leaf", direct[0]))
    image = compile_image(args, graph, module("chains") + b"".join(map(bytes, (leaf, inner, wide, relay, main))))
    with session(args, image, b"", start, flags=(*mode, depth, "8")) as (_, event):
        event("ready")
        for x in (7, 19):
            row, = event("probe")["caller_returns"]
            assert [r["value"] for r in row] == [x + 10 * i + 1 for i in reversed(range(8))]
            assert [len(r["children"]) for r in row] == [8, 8, 8, 0, 0, 0, 0, 0]
            for item in row[:3]:
                assert [r["value"] for r in item["children"]] == [item["value"] + i for i in reversed(range(8))]
        assert event("waiting")["probe_count"] == 2


def state_wire(args, root):
    image = compile_image(args, root / "state.ny", """import nil.std.system.*
let mut count: i32 = 4
let mut gain: f64 = 2.25
let mut enabled: bool = true
let mut label: text = "start"
fn main() -> i32
    count = count + 1
    println(count)
    println(arg(0))
    println(enabled)
    println(label)
    return 0
end fn
""")
    count, gain, enabled, label = map(name, (b"count", b"gain", b"enabled", b"label"))
    read = state_packet(records(count, gain, enabled, label))

    def integer(value):
        return struct.pack("!Bq", 1, value)

    def double(value):
        return struct.pack("!Bd", 2, value)

    update = count + integer(90)
    first = b"5\noriginal\n1\nstart\n"
    expected = first + b"6\noriginal\n1\nstart\n41\naccepted\n0\na\0\xffz\n"
    with session(args, image, expected) as (send, event):
        event("ready")
        event("waiting")

        def snapshot(run, values):
            send(read)
            slots = event("state_snapshot", run)["slots"]
            assert bytes.fromhex(slots.pop("label")["hex"]) == (b"a\0\xffz" if run == 3 else b"start")
            assert {key: spec["value"] for key, spec in slots.items()} == dict(
                zip(("count", "gain", "enabled"), values)), slots

        snapshot(1, (5, 2.25, True))
        # Reject malformed records inside a bounded body, then read the next
        # packet on the same socket. Neither names nor values are C strings.
        for body in (b"", b"\0\0\0", records(), struct.pack("!I", 65),
                     records(name(b"")), records(name(b"a\0b")), records(name(b"\xff")),
                     records(name(b"x" * 257)), records(count, count), records(count[:-1]),
                     records(count) + b"trailing"):
            send(state_packet(body))
            event("rejected")
        # The first record is valid. A bad second record must not install it.
        for bad in (count + integer(-1), name(b"\xff") + integer(1), gain, gain + b"\x05",
                    gain + double(float("nan")), gain + double(float("inf")),
                    gain + double(0.5)[:-1], enabled + b"\x03\x02",
                    label + struct.pack("!BI", 4, 9) + b"short"):
            send(state_packet(records(update, bad), write=True, argv=b"discarded\0"))
            event("rejected")
        send(state_packet(records(update) + b"trailing", write=True))
        event("rejected")
        # A bounded bad argv still has a state body to consume.
        send(state_packet(records(update), write=True, argv=b"missing terminator"))
        event("rejected")
        snapshot(1, (5, 2.25, True))
        send(rerun())
        event("rerun", 2)
        event("waiting", 2)
        snapshot(2, (6, 2.25, True))

        # Recover with every supported value tag and a new argument tuple.
        body = records(count + integer(40), gain + double(-3.5), enabled + b"\x03\0",
                       label + struct.pack("!BI", 4, 4) + b"a\0\xffz")
        send(state_packet(body, write=True, argv=b"accepted\0"))
        event("rerun", 3)
        event("waiting", 3)
        snapshot(3, (41, -3.5, False))

    # Oversized frames are terminal. No body follows, so this also tests
    # that the reader checks the declared size before trying to read it.
    for write in (False, True):
        with session(args, image, first, stop=None) as (send, event):
            event("ready")
            event("waiting")
            send(state_packet(b"", write=write)[:-4] + struct.pack("!I", 65537))
            event("rejected")


def cooperative(args, root):
    source = root / "point.ny"
    image = compile_image(args, source, """import nil.std.system.*
fn main() -> i32
    let mut count: i32 = 0
    while true
        let generation = hotreload.point()
        if generation == 0 then
            println(hotreload.run())
            return 0
        end if
        count = count + 1
        println(count)
        println(generation)
        println(hotreload.run())
        println(arg(0))
    end while
    return 0
end fn
""")
    expected = b"1\n1\n1\noriginal\n2\n1\n2\nnew\n3\n1\n3\nnew\n0\n"
    with session(args, image, expected) as (send, event):
        assert event("ready")["cooperative"]
        assert "exitCode" not in event("waiting")
        for run, data in ((2, b"new\0"), (3, None)):
            send(rerun(data, os.fsencode(source), 11))
            assert event("rerun", run)["cooperative"]
            assert event("probe", run)["locals"]["count"] == run
            event("waiting", run)


def polling(args, root):
    # Queue a request before the first automatic poll, while main is active.
    image = compile_image(args, root / "active.ny", """import nil.std.system.*
fn main() -> i32
    let mut i: i32 = 0
    while i < 2000
        i = i + 1
    end while
    println(arg(0))
    return 0
end fn
""")
    with session(args, image, b"original\n", STOP + rerun(b"too early\0")) as (_, event):
        event("ready")
        assert "waiting" in event("rejected")["message"]
        event("waiting")


def profile_wire(args, root):
    # Exercise the transport limit without needing a huge graph or a long loop.
    source = root / "many.nil"
    source.write_text("# NIL Textual Module\nmodule root\nfunction main -> i32:\n" +
                      "".join(f"    PUSH_CONST   0  ; line {i}\n    STORE_LOCAL  tmp  ; line {i}\n"
                              for i in range(1, 16501)) +
                      "    PUSH_CONST   0  ; line 1\n    RET  ; line 1\nend function\n")
    with session(args, source, b"", flags=("--live-profile",)) as (_, event):
        assert event("ready")["live_profile"] is True
        seen = set()
        retained_calls = 0
        for _ in range(64):
            chunk = event("profile_chunk")
            assert len(chunk["rows"]) == 256
            assert len(chunk["calls"]) == 256
            for row, calls in zip(chunk["rows"], chunk["calls"]):
                assert len(row) == 7 and all(type(n) is int and n >= 0 for n in row)
                assert type(calls) is int and 0 <= calls <= row[2]
                retained_calls += calls
                seen.add((chunk["file"], row[0]))
        assert len(seen) == 16384
        end = event("profile_end")
        assert end["truncated"] is True and end["calls"] == retained_calls
        # The site cap has no bearing on whole-VM observations.
        assert end["elapsed_ns"] > 0
        assert (end["live_bytes"], end["live_objects"], end["collections"]) == (0, 0, 0)
        event("waiting")


def collection_wire(args, root):
    # Explicit collections avoid relying on an allocator threshold. A rerun
    # and an accepted image both need fresh baselines in this same process.
    image = compile_image(args, root / "collections.ny", """import nil.std.runtime.*
let mut tick: i32 = 0
fn main() -> i32
    tick = 1 - tick
    if tick == 1 then
        collect(0)
        collect(2)
    end if
    return 0
end fn
""")
    flags = ("--live-profile-counts", "--memory-mode=safe")
    with session(args, image, b"", flags=flags) as (send, event):
        assert event("ready")["live_timing"] is False

        def completed(run, generation, collections):
            instructions = 0
            while True:
                part = event(("profile_chunk", "profile_end"), run, generation)
                if part["event"] == "profile_end":
                    break
                for row in part["rows"]:
                    assert len(row) == 7 and row[1] == 0
                    instructions += row[2]
            assert part["timing"] is False and not part["truncated"]
            assert part["untimed_instructions"] == instructions > 0
            assert part["elapsed_ns"] > 0 and part["collections"] == collections
            event("waiting", run, generation)

        completed(1, 1, 2)
        send(rerun())
        event("rerun", 2)
        completed(2, 1, 0)
        data = image.read_bytes()
        send(struct.pack("!III", len(data), 0, 0) + data)
        event("applied", 1, 2)
        completed(1, 2, 2)


def main():
    parser = argparse.ArgumentParser()
    for name in ("compiler", "interpreter"):
        parser.add_argument("--" + name, type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument("--assembler")
    parser.add_argument("--llvm", choices=("ON", "OFF"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="live wire ") as folder:
        root = Path(folder).resolve()
        ordinary(args, root)
        probe_stream(args, root)
        probe_caller(args, root)
        probe_arithmetic(args, root)
        probe_returns(args, root)
        probe_return_chains(args, root)
        state_wire(args, root)
        cooperative(args, root)
        polling(args, root)
        profile_wire(args, root)
        collection_wire(args, root)


if __name__ == "__main__":
    main()
