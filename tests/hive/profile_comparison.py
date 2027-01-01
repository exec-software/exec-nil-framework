#!/usr/bin/env python3
"""Check offline graph moves, target changes and source-entry guidance."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Graph, link
from hive.profile import by_function, call_targets, compare, read
from live_rerun import raises


def frames():
    def frame(*rows):
        sites = [dict(file=file, function="same" if node else None, id=node, instructions=count)
                 for file, node, count in rows]
        return dict(schema="nil.frame-profile.v1", sites=sites, truncated=False,
                    totals={"instructions": sum(s["instructions"] for s in sites)})

    before = frame(("a/a.hvb", 1, 6), ("b/a.hvb", 1, 2), ("kept.hvb", 1, 7), ("host.ny", None, 3))
    after = frame(("c/c.hvb", 1, 6), ("d/c.hvb", 1, 3), ("kept.hvb", 1, 7), ("host.ny", None, 4))
    moves = {"a/a.hvb": "c/c.hvb", "b/a.hvb": "d/c.hvb"}
    for diff, key in ((compare(before, after, renames=moves), "changes"),
                      (by_function(after, before=before, renames=moves), "functions")):
        assert diff["renames"] == moves and diff["delta"] == 2
        row, = diff[key]
        assert row["file"] == "d/c.hvb" and row["delta"] == 1
    assert diff["unattributed"] == dict(before=3, after=4, delta=1)
    assert compare(before, after)["total"] == 4
    for invalid in ({"a.hvb": "c/c.hvb"}, {"c/c.hvb": "a/a.hvb"}, {"kept.hvb": "c/c.hvb"},
                    {"a/a.hvb": "kept.hvb"}, {"a/a.hvb": "c/c.hvb", "b/a.hvb": "c/c.hvb"},
                    {"host.ny": "c/c.hvb"}, {"a/a.hvb": None}, ["c/c.hvb"],
                    {str(i): str(i) for i in range(129)}):
        with raises(ValueError):
            compare(before, after, renames=invalid)
    with raises(ValueError):
        by_function(after, renames=moves)
    with raises(ValueError):
        by_function(after, before=dict(before, truncated=True), renames=moves)


def program():
    local = Graph("local", ["x"])
    local.ret(local.args[0] + 1)
    g = Graph()
    g.print(g.call("local", 1))
    g.print(g.call("nil::std::text::length", "xy"))
    g.ret(0)
    return link("nil.std.text") + bytes(local) + bytes(g)


def check(profiler, folder):
    env = {k: v for k, v in os.environ.items() if k not in ("NIL_SDK", "NIL_MEMORY_PROFILE", "PYTHONPATH")}
    env["NIL_STDLIB_PATH"] = str(ROOT / "nilstd/src")

    def run(*args, status=0):
        result = subprocess.run([profiler, *args], cwd=folder, env=env, capture_output=True, timeout=45)
        assert result.returncode == status, (result.stdout, result.stderr)
        if status:
            assert not result.stdout
            return json.loads(result.stderr)["error"]
        return json.loads(result.stdout)

    before, after = folder / "before.json", folder / "after.json"
    for name, output in (("old name.hvb", before), ("new.hvb", after)):
        source = folder / name
        source.write_bytes(program())
        run(source, "--counts-only", "-I", ROOT / "nilstd/src", "--save", output)
        source.unlink()
    pair = ("--read", after, "--compare", before)
    move = ("--rename", "old name.hvb", "new.hvb")
    assert run(*pair)["total"] > 0
    for flags, key in (((), "changes"), (("--by-function",), "functions")):
        result = run(*pair, *move, *flags)
        assert result[key] == [] and result["renames"] == {"old name.hvb": "new.hvb"}
    hidden = run(*pair, "--by-target")
    assert hidden["targets"] == [] and hidden["before"] == hidden["after"] == hidden["unchanged"] == 2
    shown = run(*pair, "--by-target", "--include-unchanged")
    assert shown["targets"] == [dict(target=name, before=1, after=1, delta=0)
                                for name in ("local", "nil::std::text::length")]
    a, b = read(before), read(after)
    assert call_targets(b, before=a, include_unchanged=True) == shown
    # Equal aggregate counts can also hide two changes in opposite directions.
    for row in b["sites"]:
        if row.get("target") == "local":
            row["calls"] += 1
        if row.get("target") == "nil::std::text::length":
            row["calls"] -= 1
    changed = call_targets(b, before=a, limit=1, include_unchanged=True)
    assert changed["delta"] == changed["unchanged"] == 0
    assert changed["truncated"] and changed["total"] == 2 and changed["targets"][0]["delta"] == 1
    with raises(ValueError):
        call_targets(a, include_unchanged=True)
    for flags in ((*pair, *move, *move), (*pair, "--by-target", *move), (*pair, "--include-unchanged"),
                  ("--read", before, *move), ("--read", after, "--by-target", "--include-unchanged")):
        run(*flags, status=2)
    image = folder / "loose.nil"
    image.write_bytes(b"")
    assert "Compiled .nil" in run(image, status=2)
    assert "-I DIR" in run("module.hvb", "driver.matrix", status=2)
    for args in ((*pair, *move), ("private.hvb", "extra.ny"), ("--rename", "private.hvb")):
        message = run("--summary", *args, status=2)
        assert "private.hvb" not in message and "old name.hvb" not in message


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profiler", type=Path, required=True)
    profiler = parser.parse_args().profiler.resolve(strict=True)
    frames()
    with tempfile.TemporaryDirectory(prefix="profile moves ") as temp:
        check(profiler, Path(temp).resolve())
