#!/usr/bin/env python3
"""Check opt-in builder locations, exact snapshot identity and safe replay."""

import argparse
from contextvars import copy_context
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Graph, OriginMap, Source, check, fn, layout, show, test, trace_origins, unit, writer

HERE = Path(__file__).resolve().parent
FILE = Path(__file__).name


def increment(x):
    return x + 547392


def twice(x):
    return increment(increment(x))


def build():
    @fn(defer=True)
    def paint(x):
        return twice(x)

    @fn
    def draw(out: "array<i32>"):
        rows = writer(out, layout("i32"))
        rows.emit(32)
        show("unused local source text")
        return rows.used

    @test("unit")
    def verify():
        check(paint(3) > 0)

    raw = Graph("raw", ("x",))
    raw.ret(raw.args[0] * 3)
    return unit(paint, draw, verify, bytes(raw))


class Origins(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="builder locations ")
        self.addCleanup(folder.cleanup)
        self.graph = Path(folder.name) / "drawing.hvb"
        self.path = self.graph.with_suffix(".origins.json")

    def source(self, data):
        self.graph.write_bytes(data)
        return Source(self.graph, assembler=ASSEMBLER)

    def test_locations(self):
        with trace_origins(root=HERE) as trace:
            data = build()
        self.assertEqual(data, build())
        self.assertNotIn(FILE.encode(), data)
        src = self.source(data)
        points = trace.bind(src)
        line = increment.__code__.co_firstlineno + 1
        hits = points.find(FILE, line, function="paint", helper="increment")
        self.assertEqual(hits["total"], 4)
        key = hits["nodes"][0]["id"]
        entry = points.locate("paint", key)
        self.assertEqual((entry["path"], entry["line"], entry["helper"]), (FILE, line, "increment"))
        self.assertEqual([f["helper"] for f in entry["via"]], ["twice", "paint"])
        entry["via"].clear()
        self.assertEqual(len(points.locate("paint", key)["via"]), 2)
        self.assertIsNone(points.locate("paint", 1))  # parameter
        self.assertIsNone(points.locate("paint", src.nodes("paint")[-1]["id"]))  # implicit return
        caller = twice.__code__.co_firstlineno + 1
        self.assertEqual(points.find(FILE, caller)["total"], 0)
        self.assertEqual(points.find(FILE, caller, callers=True), hits)
        self.assertEqual(points.find(FILE, line, helper="twice")["total"], 0)
        self.assertEqual(points.find(FILE, line, function="draw")["total"], 0)
        page = points.find(FILE, line, skip=1, limit=2)
        self.assertEqual(page, dict(nodes=hits["nodes"][1:3], truncated=True, total=4))
        self.assertEqual(points.find(FILE, line, limit=0)["nodes"], [])
        for name, helper in (("draw", "draw"), ("test:unit", "verify"), ("raw", "build")):
            rows = [points.locate(name, n["id"]) for n in src.nodes(name)]
            self.assertEqual({r["helper"] for r in rows if r}, {helper})
        with trace_origins(root=HERE, depth=1) as shallow:
            self.assertEqual(build(), data)
        self.assertEqual(shallow.bind(src).locate("paint", key)["via"], [])
        with trace_origins(root=self.path.parent) as excluded:
            build()
        self.assertIsNone(excluded.bind(src).locate("paint", key))

    def test_round_trip(self):
        with trace_origins(root=HERE) as trace:
            src = self.source(build())
        points = trace.bind(src)
        points.save(self.path)
        with self.assertRaises(FileExistsError):
            points.save(self.path)
        if os.name == "posix":
            self.assertFalse(self.path.stat().st_mode & 0o077)
        data = self.path.read_text()
        for text in (str(HERE), "unused local source text", "547392"):
            self.assertNotIn(text, data)
        self.graph.unlink()
        loaded = OriginMap.load(self.path, src)
        self.assertEqual(points, loaded)
        other = self.path.with_suffix(".copy")
        loaded.save(other)
        self.assertEqual(other.read_text(), data)
        with self.assertRaises(TypeError):
            OriginMap.load(self.path, bytes(src))
        for path in ("../draw.py", "/a", "./file", "C:\\a", "new\nline", "a//b"):
            with self.assertRaises(ValueError):
                points.find(path, 3)
        for field in (dict(skip=-1), dict(limit=True), dict(callers=1), dict(helper=7)):
            with self.assertRaises(ValueError):
                points.find(FILE, 1, **field)
        for bad in ("{", '{"schema":"a","schema":"b"}', "null", "[]" * 2):
            self.path.write_text(bad)
            with self.assertRaises(ValueError):
                OriginMap.load(self.path, src)
        for field, value in (("schema", "wrong"), ("stacks", [[]]), ("stacks", [[["/tmp/p", 2, "x"]]]),
                             ("stacks", [[[FILE, True, "x"]]]), ("stacks", [[["../p", 1, "x"]]]),
                             ("stacks", [[[FILE, 1, "x"]] * 9]), ("functions", {"missing": []}),
                             ("functions", {"paint": [[2, 0], [2, 0]]}),
                             ("functions", {"paint": [[2, -1]]}), ("functions", {"paint": [[2, True]]}),
                             ("functions", {"paint": [[2, 99999]]}), ("functions", {"paint": [[99999, 0]]})):
            self.path.write_text(json.dumps(dict(json.loads(data), **{field: value})))
            with self.assertRaises((ValueError, KeyError)):
                OriginMap.load(self.path, src)
        obj = json.loads(data)
        obj["stacks"][0][0][0] = "missing-builder.py"
        self.path.write_text(json.dumps(obj))
        OriginMap.load(self.path, src)  # locations are data, no builder required

    def test_identity_and_scope(self):
        with trace_origins(root=HERE) as outer:
            old = fn(lambda x: x + 7, name="f")
            pending = Graph("late")
            pending.ret(1)
            copied = copy_context()
            with trace_origins(root=HERE) as inner:
                newer = fn(lambda x: x + 8, name="f")
            extra = fn(lambda x: x * 3, name="g")
        before = self.source(unit(old, extra))
        after = self.source(unit(newer, extra))
        outer.bind(before).save(self.path)
        inner.bind(after, functions=["f"])
        with self.assertRaisesRegex(ValueError, "match"):
            OriginMap.load(self.path, after)
        for ctx, src in ((outer, after), (inner, after), (inner, before)):
            with self.assertRaisesRegex(ValueError, "untraced"):
                ctx.bind(src)
        for data in (copied.run(bytes, pending), copied.run(build)):
            with self.assertRaisesRegex(ValueError, "untraced"):
                outer.bind(self.source(data))
        with self.assertRaises(RuntimeError):
            with outer:
                pass
        with self.assertRaises(ZeroDivisionError):
            with trace_origins(root=HERE) as broken:
                1 / 0
        with self.assertRaises(ValueError):
            broken.bind(self.source(build()))
        with trace_origins(root=HERE) as ambiguous:
            a = fn(lambda x: x * 4, name="twins")
            b = fn(lambda x: x * 4, name="twins")
        self.assertEqual(bytes(a), bytes(b))
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            ambiguous.bind(self.source(unit(a)))
        for depth in (True, 0, 9):
            with self.assertRaises(ValueError):
                trace_origins(root=HERE, depth=depth)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--assembler", required=True, type=Path)
    ASSEMBLER = parser.parse_args().assembler.resolve()
    unittest.main(argv=[sys.argv[0]])
