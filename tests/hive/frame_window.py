#!/usr/bin/env python3
"""Exercise live windows without relying on the clock or a running guest."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import FrameWindow
from hive.profile import FRAME_SCHEMA, summary


def frame(run=1, generation=1, *, size=10, timed=True, name="draw", node=1):
    def site(file, function, index, count):
        row = dict(file=file, function=function, id=index, instructions=count,
                   allocated_bytes=count * 4, allocated_objects=1, calls=1, raises=0,
                   rethrows=0, errors=0)
        if timed:
            row["ns"] = 10 * count
        return row

    sites = [site("scene.hvb", name, node, size), site("scene.hvb", name, node + 1, 3),
             site("scene.hvb", "fill", 1, 4), site("sky.hvb", name, 1, 2),
             site("waves.ny", None, None, 5), site("<vm>", None, None, 1)]
    fields = set(sites[0]) - {"file", "function", "id"}
    totals = {k: sum(s[k] for s in sites) for k in fields}
    return dict(schema=FRAME_SCHEMA, status="completed", exit_code=0, generation=generation,
                pid=27, run=run, totals=totals, sites=sites, truncated=False,
                unresolved_graphs=[], timing=timed,
                untimed_instructions=0 if timed else totals["instructions"],
                boundary=dict(elapsed_ns=run * 1_000_000, live_bytes=400 + run,
                              live_objects=5, collections=run % 2))


class Windows(unittest.TestCase):
    def test_window_and_budget(self):
        history = FrameWindow()
        first = history.record(frame())
        self.assertEqual(json.loads(json.dumps(first)), frame())
        self.assertNotIn("boundary", summary(first))
        for i in range(2, 122):
            history.record(frame(i, size=i))
        view = history(budget_ms=120, sort="instructions")
        self.assertEqual((view["first_run"], view["last_run"], view["frames"]), (2, 121, 120))
        self.assertEqual(view["metrics"]["elapsed_ns"], dict(
            mean=61500000, max=121000000, p50=61000000, p95=115000000, p99=120000000))
        self.assertEqual(view["slowest_run"], 121)
        self.assertEqual(view["metrics"]["live_bytes"]["max"], 521)
        self.assertEqual(view["metrics"]["collections"]["mean"], 0.5)
        self.assertEqual(view["missed"], 1)
        self.assertEqual(view["missed_unattributed"], 6)
        self.assertEqual(view["missed_hotspots"][0], dict(
            file="scene.hvb", function="draw", mean=124, total=124))
        self.assertEqual(view["unattributed"], 720)
        self.assertEqual(history(budget_ms=121)["missed_hotspots"], [])
        self.assertEqual(first()["frames"], 1)
        self.assertEqual(first()["metric"], "ns")
        first["sites"].clear()
        self.assertEqual(first()["hotspots"][0]["total"], 130)
        files = history(frames=1, group="file", sort="allocated", limit=2)
        self.assertEqual(files["hotspots"], [dict(file="scene.hvb", mean=512, total=512),
                                            dict(file="waves.ny", mean=20, total=20)])
        self.assertEqual((files["truncated"], files["groups"], files["unattributed"]), (True, 3, 4))

    def test_reload(self):
        history = FrameWindow()
        history.record(frame(size=9))
        history.record(frame(2, size=11))
        current = history.record(frame(generation=2, size=14, node=45))
        result = current(sort="instructions")
        self.assertEqual(result["previous"]["frames"], 2)
        self.assertEqual(result["changes"], [dict(file="scene.hvb", function="draw",
                                                  before=13, after=17, delta=4)])
        self.assertEqual(result["mean_delta"]["allocated_bytes"], 16)
        self.assertNotIn("previous", current(compare=False))
        history.record(frame(generation=3, name="paint"))
        changes = history(sort="instructions")["changes"]
        self.assertEqual([c["delta"] for c in changes], [-17, 13, -2, 2])
        self.assertEqual(current(sort="instructions"), result)
        history.record(frame(generation=5))
        self.assertNotIn("previous", history())

    def test_modes(self):
        history = FrameWindow()
        counts = history.record(frame(timed=False))
        self.assertEqual(counts(budget_ms=0.5)["missed"], 1)
        self.assertNotIn("ns", counts()["metrics"])
        self.assertEqual(counts()["metric"], "instructions")
        self.assertEqual(counts(sort="calls")["hotspots"][0]["total"], 2)
        self.assertEqual(counts(sort="errors")["hotspots"], [])
        with self.assertRaises(ValueError):
            counts(sort="time")
        old = frame(2, timed=False)
        del old["boundary"]
        old["totals"].pop("calls")
        for row in old["sites"]:
            del row["calls"]
        history.record(old)
        self.assertNotIn("slowest_run", history(frames=1))
        for options in ({}, dict(frames=1, budget_ms=20), dict(frames=1, sort="calls")):
            with self.assertRaises(ValueError):
                history(**options)
        history.record(frame(generation=2))
        with self.assertRaises(ValueError):
            history(frames=1, sort="instructions")
        self.assertEqual(history(compare=False)["frames"], 1)

    def test_counter_precision(self):
        history = FrameWindow()
        history.record(frame(size=2**53))
        history.record(frame(generation=2, size=2**53 + 1))
        result = history(sort="instructions")
        self.assertEqual(result["mean_delta"]["instructions"], 1)
        self.assertEqual(result["changes"][0]["delta"], 1)

    def test_invalid(self):
        history = FrameWindow()
        with self.assertRaises(ValueError):
            history()
        history.record(frame())
        for options in (dict(frames=True), dict(frames=121), dict(frames=0), dict(limit=False),
                        dict(limit=129), dict(budget_ms=float("nan")), dict(budget_ms=-2),
                        dict(budget_ms=True), dict(group="node"), dict(sort="live"), dict(compare=1)):
            with self.assertRaises(ValueError):
                history(**options)
        for overrides in (dict(schema="nil.profile.v1"), dict(pid=28), dict(run=1), dict(run=3),
                          dict(generation=0), dict(pid=True)):
            with self.assertRaises(ValueError):
                history.record({**frame(2), **overrides})
        history.record(frame(generation=2))
        with self.assertRaises(ValueError):
            history.record(frame(2))
        for change in (lambda x: x.update(truncated=True), lambda x: x.update(site_count=4),
                       lambda x: x.update(unresolved_graphs=["scene.hvb"]),
                       lambda x: x["sites"][1].update(id=1),
                       lambda x: x["boundary"].pop("collections"),
                       lambda x: x["totals"].update(allocated_bytes=10),
                       lambda x: x["sites"][1].update(raises=False)):
            history = FrameWindow()
            raw = frame()
            change(raw)
            invalid = history.record(raw)
            self.assertEqual(invalid, raw)
            history.record(frame(2))
            with self.assertRaises(ValueError):
                history()
            self.assertEqual(history(frames=1)["last_run"], 2)

    def test_memory_limits(self):
        history = FrameWindow()
        with patch("hive.frames._MAX_GROUPS", 8):
            history.record(frame())
            history.record(frame(2))
            self.assertEqual(history()["frames"], 1)
        with patch("hive.frames._MAX_NAMES", 10):
            history.record(frame(3))
            with self.assertRaises(ValueError):
                history(frames=1)
        with patch("hive.frames._MAX_SITES", 5):
            with self.assertRaises(ValueError):
                history.record(frame(4))(frames=1)
        invalid = frame(5)
        invalid["sites"][-1]["calls"] = 2
        invalid["sites"][0]["calls"] = 0
        with self.assertRaises(ValueError):
            history.record(invalid)(frames=1)
        self.assertEqual(history.record(frame(6))(frames=1)["last_run"], 6)


if __name__ == "__main__":
    unittest.main()
