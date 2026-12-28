#!/usr/bin/env python3
"""Offline origin lookups for nodes, slices and eager-call reviews."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Source, call, fn, trace_origins, unit


def blend(x):
    return call("blend_color", x)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--assembler", type=Path, required=True)
    assembler = parser.parse_args().assembler.resolve()
    with tempfile.TemporaryDirectory(prefix="origin queries ") as folder:
        path = Path(folder) / "scene.hvb"
        sidecar = path.with_suffix(".origins.json")

        @fn
        def plain(x):
            return (x > 0).select(blend(x), 0)

        with trace_origins(root=Path(__file__).resolve().parent) as trace:
            @fn
            def paint(x):
                color = blend(x)
                return (x > 0).select(color, x)

            original = unit(paint, plain)
        path.write_bytes(original)
        source = Source(path, assembler=assembler)
        mapping = trace.bind(source, functions=("paint",))
        mapping.save(sidecar)
        saved = sidecar.read_bytes()

        def query(*args, status=0, reason=""):
            result = subprocess.run(
                [sys.executable, "-B", "-m", "hive", path, *map(str, args)],
                cwd=folder, capture_output=True, text=True, timeout=30,
                env=dict(os.environ, PYTHONPATH=str(ROOT), NIL_SDK=str(assembler.parent)))
            assert result.returncode == status, (args, result.stdout, result.stderr)
            if status:
                assert not result.stdout, result.stdout
                if status == 2:
                    assert "--origins requires" in result.stderr, result.stderr
                else:
                    message = json.loads(result.stderr)["error"]
                    assert message and reason in message, result.stderr
            return result.stdout

        def check(args, bare, **fields):
            # No new fields, whitespace or ordering changes without the flag.
            assert query(*args) == json.dumps(bare, separators=(",", ":")) + "\n"
            actual = json.loads(query(*args, "--origins", sidecar))
            assert actual == json.loads(json.dumps(dict(bare, **fields))), actual

        report = source.eager_calls()
        mapped, missing = report["calls"]
        key, choice = mapped["call"], mapped["select"]
        origin = mapping.locate("paint", key)
        select_origin = mapping.locate("paint", choice)
        assert origin["path"] == Path(__file__).name
        assert origin["line"] == blend.__code__.co_firstlineno + 1
        assert origin["helper"] == "blend" and select_origin["helper"] == "paint"
        assert origin["via"][0]["helper"] == "paint"
        node = source.node("paint", key)
        check(("paint", key), node, origin=origin)
        for flag, position in (("--offset", node["offset"]), ("--line", node["offset"] + 1)):
            check((flag, position), dict(node, function="paint"), origin=origin)
        check(("plain", missing["call"]), source.node("plain", missing["call"]), origin=None)
        implicit = source.nodes("paint")[-1]["id"]
        check(("paint", implicit), source.node("paint", implicit), origin=None)

        up = source.slice("paint", choice)
        origins = {}
        for node_id, *_ in up["nodes"]:
            location = mapping.locate("paint", node_id)
            if location is not None:
                origins[str(node_id)] = location
        assert str(choice) in origins and str(key) in origins and "1" not in origins
        check(("paint", choice, "--slice", "up"), up, origins=origins)
        down = source.slice("paint", key, "down", effects=True, limit=1)
        check(("--offset", node["offset"], "--slice", "down", "--effects", "--limit", 1),
              down, origins={str(key): origin})
        check(("plain", missing["call"], "--slice", "up"),
              source.slice("plain", missing["call"]), origins={})

        rows = [dict(mapped, origin=origin, select_origin=select_origin),
                dict(missing, origin=None, select_origin=None)]
        check(("--eager-calls",), report, calls=rows)
        check(("paint", "--eager-calls"), source.eager_calls("paint"), calls=rows[:1])
        check(("--eager-calls", "--skip", 1, "--limit", 1),
              source.eager_calls(skip=1, limit=1), calls=rows[1:])

        other = path.with_name("edited.hvb")
        for args in ((), ("paint",), ("--diff", path), ("paint", "--find-int", 0),
                     ("paint", key, "--call", "replacement", "-o", other),
                     ("paint", choice, "--rewire", 1, key, "--apply"),
                     ("paint", key, "--int", 9)):
            query(*args, "--origins", sidecar, status=2)
        assert not other.exists() and path.read_bytes() == original
        assert sidecar.read_bytes() == saved

        # A valid graph with the same traced function and node IDs is still
        # a different snapshot if the untraced declaration has changed.
        path.write_bytes(bytes(paint))
        query("paint", key, "--origins", sidecar, status=1, reason="does not match")
        query("--eager-calls", "--origins", sidecar, status=1, reason="does not match")
        path.write_bytes(original)
        query("paint", key, "--origins", other, status=1)


if __name__ == "__main__":
    main()
