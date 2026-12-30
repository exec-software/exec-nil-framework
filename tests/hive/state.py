#!/usr/bin/env python3
"""Check same-module graph storage in the reader, editor, VM and native backend."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Graph, LiveSession, Source, fn, module, show, state, unit
from hive.hvb import block, emit, field, node


def program(label):
    total = state("total", "i64", 5_000_000_000)
    minimum = state("minimum", "i64", -(1 << 63))
    count = state("count", "i32", -2)
    mask = state("mask", "u8", 255)
    name = state("label", "text", label)
    gain = state("gain", "f64", 1.5)
    enabled = state("enabled", "bool", False)
    assert (total.name, total.kind) == ("total", "i64")

    @fn
    def advance(delta: "i64") -> "i64":
        old = total.v
        total.v = old + delta
        return old

    @fn
    def main():
        show(advance(7))
        show(total.v)
        show(minimum.v)
        count.v = count.v + 3
        show(count.v)
        mask.v = (mask.v - 8).cast("u8")
        show(mask.v.cast("i32"))
        show(enabled.v.select(100, 200))
        enabled.v = True
        show(enabled.v.select(100, 200))
        gain.v = gain.v + 1.75
        show((gain.v * 4.0).cast("i32"))
        before = name.v
        name.v = "done"
        show(before)
        show(name.v)
        return 0

    # A function may appear before the typed slot it references.
    return unit(module("store"), advance, total, minimum, count, mask, gain, enabled, name, main)


def run(*cmd, reject=None):
    result = subprocess.run(cmd, capture_output=True, timeout=45)
    if reject is None:
        assert result.returncode == 0, (cmd, result.stdout, result.stderr)
    else:
        assert result.returncode and reject in result.stderr + result.stdout, (
            cmd, result.stdout, result.stderr)
    # Windows text streams may expand console newlines even in a pipe.
    return result.stdout.replace(b"\r\n", b"\n") if os.name == "nt" else result.stdout


def execute(args, root):
    source = root / "store.hvb"
    copy = root / "copied.hvb"
    image = root / "program.nil"
    app = root / ("native.exe" if os.name == "nt" else "native")
    for label in (b'raw \xff "quote" \\slash', bytes(range(256))):
        data = program(label)
        source.write_bytes(data)
        run(args.assembler, "--hvb-roundtrip", source, "-o", copy)
        assert copy.read_bytes() == data
        expected = (b"5000000000\n5000000007\n-9223372036854775808\n1\n247\n200\n100\n13\n"
                    + label + b"\ndone\n")
        build = [args.compiler, "-q", "--no-stdlib", copy]
        for flags in ([], ["--emit-binary-nil"]):
            run(*build, "--no-bundle", *flags, "-o", image)
            assert run(args.interpreter, "--no-ai", "--strict-bounds", image) == expected
        if args.llvm == "ON":
            # Include every possible byte in a text global. Both the old
            # value and its replacement must survive the store intact.
            run(*build, "--native", "-o", app)
            assert run(app) == expected
            assert run(*build, "--native", "--jit", "-o", root / "jit") == expected

    graph = Source(source, compiler=args.compiler, assembler=args.assembler)
    assert graph.check()["success"]
    read, write = graph.node("advance", 2), graph.node("advance", 4)
    assert (read["op"], read["target"], read["effect"]) == ("get_global", "total", 0)
    assert (write["op"], write["target"], write["inputs"], write["effect"]) == (
        "set_global", "total", (3,), 2)
    part = graph.slice("advance", 4, effects=True)
    assert [2, "get_global", "total"] in part["nodes"] and [2, 4, "e"] in part["edges"]
    edited = graph.rewire("advance", 4, 0, 1).node("advance", 4)
    assert edited == dict(write, inputs=(1,))


def invalid(args, root):
    for name in ("", "__hvb_1", "9x", "a::b", "a.b", "a-b", "a b", "é"):
        for build in (lambda: state(name, "i32", 0), lambda: Graph().get_global(name)):
            try:
                build()
            except ValueError:
                continue
            raise AssertionError(name)
    for kind, value in (("i32", 2**31), ("i64", -2**63 - 1), ("i32", True),
                        ("u8", -1), ("u8", 256), ("u8", False), ("bool", 1),
                        ("text", 123), ("f64", float("nan")), ("void", 0)):
        try:
            state("slot", kind, value)
        except (ValueError, TypeError):
            continue
        raise AssertionError((kind, value))
    try:
        Graph("f", ["the-slot"]).set_global("the_slot", 1)
    except ValueError:
        pass
    else:
        raise AssertionError("parameter could shadow a global")

    source = root / "bad.hvb"
    slot = bytes(state("total", "i32", 1))
    getter = b"\x76\1\0" + field("total")
    setter = b"\x77\2\1" + field("total") + b"\1"
    frozen = node(0x14, field("total"), field("i32"), emit(1))

    def wire(*ops, param=b""):
        return node(0x12, field("f"), param, node(0x43, b"\1", *ops))

    for data, reason in (
        (wire(getter), b"same-module global"),
        (slot + module("other") + wire(getter), b"same-module global"),
        (slot + slot + wire(getter), b"same-module global"),
        (slot + wire(b"\x76\2\0" + field("total"),
                     param=node(0x13, field("total"), field("i32"))), b"shadowed"),
        (slot + node(0x12, field("outer"), block(wire(getter))), b"shadowed"),
        (wire(b"\x76\1\0" + field("__hvb_1")), b"invalid graph global"),
        (wire(b"\x76\1\0" + field("a-b")), b"invalid graph global"),
        (slot + wire(getter, setter[:2] + b"\0" + setter[3:]), b"expects effect"),
        (slot + wire(getter, setter[:-1] + b"\3"), b"unavailable value"),
        (frozen + wire(getter, setter), b"immutable graph global"),
    ):
        source.write_bytes(data)
        run(args.assembler, "--hvb-check", source, reject=reason)

    wrong = Graph()
    wrong.set_global("total", "not an integer")
    wrong.ret(0)
    source.write_bytes(slot + bytes(wrong))
    run(args.compiler, "-q", "--no-stdlib", "--no-bundle", source,
        "-o", root / "bad.nil", reject=b"i32")


def live(args, root):
    sdk = root / "sdk"
    sdk.mkdir()
    (sdk / "hive").symlink_to(ROOT / "hive", target_is_directory=True)
    for tool in ("compiler", "assembler", "interpreter"):
        (sdk / ("nil" + tool)).symlink_to(getattr(args, tool))
    slot = state("frames", "i64", 0)

    @fn
    def main():
        slot.v = slot.v + 1
        show(slot.v)
        return 0

    source, output = root / "frames.hvb", root / "output"
    source.write_bytes(unit(module("frames"), slot, main))
    with output.open("wb") as out, LiveSession(source, sdk=sdk, cwd=root, stdout=out,
                                               wait_for_fix=False) as vm:
        first = vm.wait(timeout=15)
        second = vm.rerun(timeout=15)
        assert first["pid"] == second["pid"] and second["generation"] == 1
        assert first["run"] == 1 and second["run"] == 2
        graph = Source(source, compiler=args.compiler, assembler=args.assembler)
        mask = state("mask", "u8", 255)
        raw = state("raw", "text", b"\0\xff")

        def observe(value):
            show(raw.v)
            show(mask.v.cast("i32"))
            mask.v = (mask.v - 1).cast("u8")
            return value

        key = next(n["id"] for n in graph.nodes("main") if n["name"] == "g_ret")
        vm.apply(graph.with_state(mask, raw).splice("main", key, 0, observe), timeout=15)
        assert vm.state["preserved"] == 1
        assert {s["type"] for s in vm.state["added"]} == {"u8", "text"}
        vm.rerun(timeout=15)
    assert output.read_bytes() == b"1\n2\n3\n\0\xff\n255\n4\n\0\xff\n254\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=lambda p: Path(p).resolve(strict=True))
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="hive state ") as folder:
        root = Path(folder).resolve()
        execute(args, root)
        invalid(args, root)
        if os.name == "posix":
            live(args, root)
