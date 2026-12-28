#!/usr/bin/env python3
"""Exercise the packaged probe API and CLI against the real NIL VM."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Graph, link, module
from hive.debug import probe


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "debugger", "assembler"):
        parser.add_argument("--" + tool, required=True, type=Path)
    tools = {key: path.resolve(strict=True) for key, path in vars(parser.parse_args()).items()}

    with tempfile.TemporaryDirectory(prefix="hive debug ") as directory:
        root = Path(directory).resolve()
        entry = root / "main.hvb"
        dependency = root / "counter.hvb"
        ny = root / "bridge.ny"
        matrix = root / "maths.matrix"

        bump = Graph("bump", [("n", "i32", "ref")], public=True)
        n, = bump.args
        previous = n.read()
        n.store(previous + 1)
        bump.ret(previous)
        dependency.write_bytes(module("counter") + bytes(bump))
        store = dependency.read_bytes().index(bytes([0x51, 5, 2, 1, 4]))

        g = Graph()
        cell = g.cell(40)
        g.invoke("counter::bump", cell)
        value = g.call("counter::bump", cell)
        g.print(g.call("bridge::relay", value.cast("i64")))
        g.ret(0)
        entry.write_bytes(module("app") + link("counter") + link("bridge") + bytes(g))
        ny.write_text("module bridge\nimport maths\npub fn relay(raw: i64) -> i64\n"
                      "    return maths::relay(raw)\nend fn\n", encoding="utf-8")
        matrix.write_text("book maths\npublic relay receives raw as number returns number begin paragraph\n"
                          "    give raw plus 5\nend paragraph\n", encoding="utf-8")

        def inspect(*args, **kwargs):
            result = probe(entry, *args, includes=(root,), **tools, **kwargs)
            assert json.loads(json.dumps(result)) == result
            return result

        # The selected store has yet to mutate n. Local 4 is its new value.
        for current, condition in ((40, ""), (41, "n == 41")):
            result = inspect("bump", 5, source=dependency, condition=condition)
            assert result["source"] == str(dependency) and result["function"] == "bump", result
            assert result["node"] == 5 and result["opcode"] == "g_store", result
            assert result["offset"] == store and result["line"] == store + 1, result
            assert result["inputs"] == [1, 4], result
            assert result["locals"]["n"] == current, result
            assert result["values"] == {"2": current, "3": 1, "4": current + 1}, result
            assert [f["fn"] for f in result["stack"]] == ["counter__bump", "main"], result

        focused = inspect("bump", 5, source=dependency, condition="n == 41", slice_limit=3)
        assert focused["values"] == {"1": 41, "4": 42}, focused
        assert focused["truncated"] and len(focused["nodes"]) == 3, focused
        assert "locals" not in focused and "stack" not in focused
        assert inspect("bump", 5, source=dependency, slice_limit=8,
                       effects=True)["values"] == {"1": 40, "2": 40, "3": 1, "4": 41}

        # Two text modules both define relay. Resolve the breakpoint by path.
        for source, line in ((ny, 4), (matrix, 3)):
            result = inspect(source=source, line=line)
            assert result["source"] == str(source) and result["line"] == line, result
            assert result["locals"]["raw"] == 41 and "values" not in result, result
            assert result["fn"] == source.stem + "__relay", result

        for options, error, message in (
            (dict(function="bump", node=999, source=dependency), KeyError, "unknown node"),
            (dict(function="main", node=1, line=1), ValueError, "node ID"),
            (dict(source=ny, line=4, slice_limit=2), ValueError, "requires Hivemind"),
            (dict(function="main", node=1, slice_limit=0), ValueError, "positive"),
            (dict(function="main", node=1, effects=True), ValueError, "requires slice_limit"),
            (dict(source=ny, line=999), RuntimeError, "no executable instruction"),
            (dict(source=ny, line=4, condition="raw > 100"), RuntimeError, "before reaching"),
        ):
            try:
                inspect(**options)
            except error as exc:
                assert message in str(exc), exc
            else:
                raise AssertionError(f"unexpected probe hit for {options}")

        command = [sys.executable, "-B", "-m", "hive.debug", entry,
                   "--function", "main", "--node", "5", "-I", root]
        for name, path in tools.items():
            command.extend(("--" + name, path))
        result = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=30)
        assert result.returncode == 0 and not result.stderr, result
        snapshot = json.loads(result.stdout)
        assert snapshot["values"]["2"] == 42 and snapshot["values"]["4"] == 41, snapshot
        assert snapshot["opcode"] == "g_cast" and "5" not in snapshot["values"], snapshot

        compact = subprocess.run([*command, "--slice", "2"], cwd=ROOT,
                                 capture_output=True, timeout=30, check=True)
        focus = json.loads(compact.stdout)
        assert focus["values"] == {"4": 41} and focus["root"] == 5, focus
        assert len(compact.stdout) < len(result.stdout)

        g = Graph()
        g.print("a" * 300)
        g.ret(0)
        entry.write_bytes(bytes(g))
        clipped = inspect("main", 2, slice_limit=2)
        assert clipped["omitted"] == {"1": 302} and not clipped["values"], clipped


if __name__ == "__main__":
    main()
