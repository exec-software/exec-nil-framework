#!/usr/bin/env python3
"""Check binary sources, compact authoring, and failure-safe graph editing."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import (Binary, Call, Rejected, Source, attempt, branch, break_if, cell,
                  fn, loop, raise_, record, ref, ret, scope, select, show, struct, unit)
from hive.samples.generate import EXAMPLES, HERE


def fails(kind, operation):
    try:
        operation()
    except kind as error:
        return error
    raise AssertionError(f"expected {kind.__name__}")


def returns():
    @fn
    def answer():
        ret(42)

    @fn
    def positive(n) -> bool:
        branch(n > 0, lambda: ret(True), lambda: ret(False))

    @fn
    def fail() -> int:
        raise_(struct("Fault", code=9))

    @fn
    def resolve(n):
        def body():
            branch(positive(n), lambda: scope(lambda: ret(n)), lambda: ret(fail()))
        attempt(body, [("Fault", lambda f: ret(f.field("code")))])

    @fn
    def silent():
        ret()

    @fn
    def once(n):
        loop(lambda: branch(n > 0, lambda: ret(n)))

    @fn
    def main() -> int:
        silent()
        show(select(positive(1), once(answer()), 0))
        show(select(positive(0), 0, answer()))
        show(resolve(7))
        show(resolve(0))
        ret(0)

    assert answer.result == resolve.result == "i32"
    assert positive.result == "bool" and silent.result is None
    assert bytes(answer) == bytes(fn(lambda: 42, name="answer"))
    assert bytes(silent) == bytes(fn(lambda: None, name="silent"))

    def wrong_void() -> None:
        ret(1)

    def missing() -> int:
        branch(True, lambda: ret(1))

    def mixed(n):
        branch(n > 0, lambda: ret(), lambda: ret(n))

    def incomplete(n):
        branch(n > 0, lambda: ret(n))

    def loop_fallthrough(n):
        def tick():
            break_if(n > 0)
            ret(n)
        loop(tick)

    for bad in (wrong_void, missing, mixed, incomplete, loop_fallthrough):
        error = fails(TypeError, lambda: fn(bad))
        assert "return value" in str(error)
    return unit(record("Fault", code="i32"), answer, positive, fail, resolve, silent, once, main)


def graph_replacement(path, tools, execute):
    from hive import Graph, hvb, state

    bias = state("bias", "i32", 7)

    @fn
    def mix_color(x):
        return x + bias.v

    @fn
    def main():
        show(mix_color(5))
        return 0

    # Embed identical bytes ahead of the real declaration. Byte search would
    # alter the wrong occurrence. The decorated function also uses module state.
    @fn
    def payload() -> str:
        return bytes(mix_color)

    note = hvb.annotation("doc", "Retain this annotation")
    original = unit(bias, payload, hvb.decorate(mix_color, note), main)
    path.write_bytes(original)
    src = Source(path, **tools)
    assert src.graph_declaration("mix_color") == bytes(mix_color)
    graph = Graph("mix_color", ["x"], result="i32")
    graph.ret((graph.args[0] + 1) * graph.get_global("bias"))
    changed = src.replace_graph("mix_color", graph)
    assert bytes(changed) == unit(bias, payload, hvb.decorate(graph, note), main)
    assert changed.same_except(src, "mix_color")
    assert changed.graph_declaration("mix_color") == bytes(graph)
    restored = changed.replace_graph("mix_color", src.graph_declaration("mix_color"))
    assert restored is not src and bytes(restored) == original
    execute(changed.save(path.with_name("replaced.hvb")), b"42\n")

    tree = hvb.fn("mix_color", ["x"], "i32", hvb.ret(0))
    for bad in (tree, b"", bytes(graph)[:-1], unit(bytes(graph), main), unit(main, bytes(graph)),
                hvb.decorate(graph, note), fn(lambda x: x, name="other"),
                fn(lambda x: x, name="mix-color"), fn(lambda y: y, name="mix_color"),
                fn(lambda x: x, name="mix_color", public=True),
                fn(lambda x: x, name="mix_color", proofs=[hvb.ensures("n", True)])):
        fails(ValueError, lambda: src.replace_graph("mix_color", bad))
    for param, result in (("i64", "i32"), ("i32", "i64")):
        wrong = Graph("mix_color", [("x", param)], result=result)
        wrong.ret(wrong.args[0])
        fails(ValueError, lambda: src.replace_graph("mix_color", wrong))
    broken = Graph("mix_color", ["x"], result="i32")
    broken.ret("wrong result")
    fails(Rejected, lambda: src.replace_graph("mix_color", broken))
    fails(TypeError, lambda: src.replace_graph("mix_color", 42))

    # Submit in reverse wire order. Shrinking the payload moves the decorated
    # graph, which grows in the same edit. Only the final module is checked.
    @fn(name="payload")
    def small() -> str:
        return "x"

    with patch.object(Source, "check", autospec=True, side_effect=Source.check) as check:
        batch = src.replace_graphs({"mix_color": graph, "payload": bytes(small)})
        check.assert_called_once_with(batch)
    assert bytes(batch) == unit(bias, small, hvb.decorate(graph, note), main)
    assert batch.same_except(src, "payload", "mix_color")
    execute(batch.save(path.with_name("batch.hvb")), b"42\n")
    assert bytes(batch.replace_graphs({"payload": payload, "mix_color": mix_color})) == original

    fails(TypeError, lambda: src.replace_graphs([("payload", small)]))
    fails(ValueError, lambda: src.replace_graphs({}))
    for bad in (fn(lambda y: y, name="mix_color"), unit(bytes(graph), fn(lambda: 1, name="extra"))):
        fails(ValueError, lambda: src.replace_graphs({"payload": small, "mix_color": bad}))
    error = fails(Rejected, lambda: src.replace_graphs({"payload": small, "mix_color": broken}))
    assert any(d.get("function") == "mix_color" and d.get("node") == 3
               and d["code"] == "NIL0002" for d in error.diagnostics), error.diagnostics
    assert bytes(src) == path.read_bytes() == original

    for other, error in ((unit(mix_color, bytes(graph)), KeyError), (tree, ValueError),
                         (hvb.node(0x70, hvb.field("Mixer"), bytes(graph)), ValueError)):
        path.write_bytes(unit(bias, other))
        source = Source(path, **tools)
        fails(error, lambda: source.graph_declaration("mix_color"))
        fails(error, lambda: source.replace_graph("mix_color", graph))


def editor_queries(path, tools, env):
    @fn
    def constants():
        for value in (True, 1, 1.0, -0.0, 0.0, b"\0\xff", b"\0\xfe"):
            show(value)
        branch(False, lambda: show(1))

    @fn
    def main():
        for _ in range(34):
            show(-7)
        return 0

    data = unit(constants, main)
    path.write_bytes(data)
    src = Source(path, **tools)
    # Host equality collapses True, 1 and 1.0 as well as the two signed zeros.
    # The second integer lives inside a branch, and both texts have the same length.
    for value, ids in ((True, (1,)), (1, (3, 16)), (1.0, (5,)), (-0.0, (7,)), (0.0, (9,)),
                       (b"\0\xff", (11,)), (b"\0\xfe", (13,)), (-7, ())):
        assert src.literal_ids("constants", value) == ids
    for old in (1, -7):
        fails(ValueError, lambda: src.edit_literal("constants", old, 8))
    edited = src.edit_literal("constants", b"\0\xff", b"longer\0text")
    assert edited.literal_ids("constants", b"longer\0text") == (11,)
    assert edited.literal_ids("constants", b"\0\xfe") == (13,)
    assert bytes(src) == data

    def cli(*args, status=0):
        result = subprocess.run([sys.executable, "-B", "-m", "hive", path, *args],
                                cwd=path.parent, env=env, capture_output=True, timeout=30)
        assert result.returncode == status, (args, result.stdout, result.stderr)
        if not status:
            return json.loads(result.stdout)

    query = ("main", "--find-int", "-7")
    assert cli(*query) == {"function": "main", "ids": list(range(1, 64, 2)),
                           "total": 34, "truncated": True}
    assert cli(*query, "--skip", "32", "--limit", "2") == {
        "function": "main", "ids": [65, 67], "total": 34, "truncated": False}
    assert cli(*query, "--limit", "0") == {
        "function": "main", "ids": [], "total": 34, "truncated": True}
    assert cli("main", "--find-int", "0")["ids"] == [69]
    assert cli("main", "--find-int", "1") == {
        "function": "main", "ids": [], "total": 0, "truncated": False}
    for option in ("--limit", "--skip"):
        cli(*query, option, "-1", status=1)
    for args in (("--find-int", "1"), ("main", "1", "--find-int", "-7"),
                 (*query, "--int", "8", "--apply"), (*query, "--apply")):
        cli(*args, status=2)
    assert path.read_bytes() == data

    # Copy selected declarations, leaving the donor's extra function behind.
    donor, output = path.with_name("donor.hvb"), path.with_name("copied.hvb")
    empty, answer = fn(lambda: None, name="constants"), fn(lambda: 42, name="main")
    source = unit(empty, answer, fn(lambda: 1, name="extra"))
    donor.write_bytes(source)
    copy, names = ("--copy-graphs", donor), ["main", "constants"]
    assert cli(*copy, *names) == {"graphs": names, "saved": None}
    assert path.read_bytes() == data and not output.exists()
    assert cli(*copy, *names, "-o", output) == {"graphs": names, "saved": str(output)}
    assert output.read_bytes() == unit(empty, answer) and path.read_bytes() == data
    for args in (copy, (*copy, "main", "main"), ("main", *copy, "main"), ("main", "1", *copy, "main")):
        cli(*args, status=2)
    for missing in ("missing", "extra"):  # Absent in the donor or in the target.
        cli(*copy, "main", missing, "--apply", status=1)
        assert path.read_bytes() == data
    assert cli(*copy, "main", "--apply") == {"graphs": ["main"], "saved": str(path.resolve())}
    assert path.read_bytes() == unit(constants, answer) and donor.read_bytes() == source


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", required=True, choices=("ON", "OFF"))
    options = parser.parse_args()
    compiler = options.compiler.resolve(strict=True)
    assembler = options.assembler.resolve(strict=True)
    interpreter = options.interpreter.resolve(strict=True)
    tools = dict(compiler=compiler, assembler=assembler)

    def run(*args, status=0):
        result = subprocess.run(args, cwd=root, capture_output=True, timeout=60)
        if result.returncode != status:
            raise AssertionError((args, result.stdout, result.stderr))
        return result.stdout.replace(b"\r\n", b"\n")

    def execute(path, expected, native=False):
        out = root / "test.nil"
        run(compiler, "-q", "--no-stdlib", "--no-bundle", "--emit-binary-nil", path, "-o", out)
        assert run(interpreter, "--strict-bounds", out) == expected, path
        if native and options.llvm == "ON":
            app = root / ("run.exe" if os.name == "nt" else "run")
            run(compiler, "-q", "--no-stdlib", "--native", path, "-o", app)
            assert run(app) == expected, path

    with tempfile.TemporaryDirectory(prefix="hive samples ") as folder:
        root = Path(folder)
        outputs = (
                "Hello, 世界 🌍\n", "568\n", "cleanup\n6\ncleanup\n0\n", "42\n",
                "x=6 y=8 🌊{\\}\n5\n30\n48\n", "42\n43\n")
        assert len(outputs) == len(EXAMPLES)
        for (name, build), expected in zip(EXAMPLES.items(), outputs):
            path = HERE / (name + ".hvb")
            data = path.read_bytes()
            assert data == build(), f"stale {path}"
            duplicate = root / "copy.hvb"
            run(assembler, "--hvb-roundtrip", path, "-o", duplicate)
            assert duplicate.read_bytes() == data
            execute(duplicate, expected.encode(), True)

        path = root / "main.hvb"
        path.write_bytes(returns())
        execute(path, b"42\n42\n7\n9\n", True)
        path.write_bytes(EXAMPLES["04-multiply"]())
        src = Source(path, **tools)
        assert src.functions() == [("main", 6)]
        assert src.node("main", 2)["value"] == 7
        assert src.users("main", 2) == (3,)
        assert src.node("main", 3)["operator"] == "*"
        assert src.node("main", 6)["effect"] == 4
        fails(Rejected, lambda: src.edit_literal("main", 7, b"wrong"))
        bad = fails(Rejected, lambda: src.edit("main", {2: b"wrong"}))
        assert any(d.get("node") == 3 and d["function"] == "main" and d["code"] == "NIL0002"
                   for d in bad.diagnostics), bad.diagnostics
        assert path.read_bytes() == bytes(src)
        fails(KeyError, lambda: src.edit("main", {999: 1}))
        fails(TypeError, lambda: src.edit("main", {4: 1}))
        fails(ValueError, lambda: src.edit("main", {3: Binary("+", 1, 999)}))
        candidate = src.edit("main", {2: 9})
        assert bytes(src.edit_literal("main", 7, 9)) == bytes(candidate)
        assert bytes(src) != bytes(candidate)
        other = candidate.save(root / "other.hvb")
        execute(other, b"54\n")
        fails(FileExistsError, lambda: candidate.save(other))
        larger = src.edit("main", {2: 11000, 3: Binary("-", 2, 1)})
        assert larger.node("main", 3)["offset"] > src.node("main", 3)["offset"]
        assert larger.node("main", 3)["users"] == (4,)
        larger.save()
        fails(RuntimeError, candidate.save)
        execute(path, b"10994\n")

        # Earlier compact-tree byte literal example, before graph v1.
        path.write_bytes(bytes.fromhex("1201046d61696e01036933321a1c2a0f2f03062f030700001b2f0300000000"))
        Source(path, **tools).replace_operand("main", 1, 9).save()
        execute(path, b"54\n")

        @fn
        def swap(a:ref, b:ref):
            a.v, b.v = b.v, a.v

        @fn
        def add(a, b):
            return a + b

        @fn
        def subtract(a, b):
            return a - b

        @fn
        def main():
            a, b = cell(3), cell(8)
            swap(a, b)
            show(add(a.v, b.v))
            return 0

        path.write_bytes(unit(swap, add, subtract, main))
        execute(path, b"11\n", True)
        src = Source(path, **tools)
        # The assembled bytes would be identical to the original, but neither
        # replacement owns exactly one declaration.
        fails(ValueError, lambda: src.replace_graphs({"add": unit(add, subtract), "subtract": b""}))
        call = next(n["id"] for n in src.nodes("main") if n["name"] == "g_call")
        assert src.node("main", call)["target"] == "add"
        src.edit("main", {call: Call("subtract")}).save()
        execute(path, b"5\n")
        fails(RuntimeError, lambda: add(2, 3))
        env = dict(os.environ, NIL_SDK=str(compiler.parent), PYTHONPATH=str(ROOT))
        cmd = [sys.executable, "-B", "-m", "hive", str(path), "main", str(call)]
        before = path.read_bytes()
        for flags in ([], ["--call", "add"], ["--call", "add", "--apply"]):
            response = subprocess.check_output([*cmd, *flags], cwd=root, env=env, timeout=30)
            assert json.loads(response)["target"] == ("add" if flags else "subtract")
            assert (path.read_bytes() != before) == ("--apply" in flags)
        execute(path, b"11\n")
        editor_queries(root / "literals.hvb", tools, env)
        graph_replacement(root / "graph.hvb", tools, execute)


if __name__ == "__main__":
    main()
