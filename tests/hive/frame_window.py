#!/usr/bin/env python3
"""Exercise live windows without relying on the clock or a running guest."""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import FrameWindow, NodeCosts, OriginMap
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


def generator_map(digest, node):
    bound = Mock(spec=OriginMap)
    bound.digest = digest
    point = dict(path="tools/draw.py", helper="pixels", line=23,
                 via=[dict(path="caller.py", helper="setup", line=57)])
    bound.locate.side_effect = lambda name, key: (
        point if name == "draw" and key in (node, node + 1) else None)
    return bound


class MeasuredNodes(unittest.TestCase):
    def setUp(self):
        self.bound = generator_map("a" * 64, 1)
        self.maps = {"scene.hvb": self.bound}

    def receipt(self, run=1, *, size=1, timed=False):
        raw = frame(run, timed=timed, size=size)
        raw["graph_digests"] = {"scene.hvb": self.bound.digest}
        for site, op in zip(raw["sites"], ("binary", "branch", "call", "write")):
            site["op"] = op
        return raw

    def test_rank_measured_nodes_only(self):
        history, costs = FrameWindow(origins=self.maps), NodeCosts(origins=self.maps)
        for run, size in ((2, 1), (3, 3)):
            raw = self.receipt(run, size=size)
            raw["sites"][0].update(operator="+", value="private")
            raw["sites"].reverse()
            costs.record(history.record(raw))
            raw["sites"].clear()
        row, = history(group="origin")["hotspots"]
        best = dict(id=2, op="branch", total=6, mean=3)
        other = dict(id=1, op="binary", operator="+", total=4, mean=2)
        self.assertEqual(costs.at(row, limit=1),
                         dict(nodes=[best], total=10, remainder=4, truncated=True))
        self.assertEqual(costs.at(row),
                         dict(nodes=[best, other], total=10, remainder=0, truncated=False))
        # Both the line and the frame count must match the measured interval.
        for bad in (dict(row, total=9), dict(row, mean=10), dict(row, line=24),
                    dict(row, function="other"), dict(row, file="other.hvb"), {}, None):
            for query in (costs.at, costs.operations):
                with self.assertRaises(ValueError):
                    query(bad)
        for limit in (True, 0, 129):
            for query in (costs.at, costs.operations):
                with self.assertRaises(ValueError):
                    query(row, limit=limit)

    def test_operation_groups_include_nodes_outside_the_id_ranking(self):
        history, costs = FrameWindow(origins=self.maps), NodeCosts(origins=self.maps)
        point = self.bound.locate("draw", 1)
        self.bound.locate.side_effect = lambda name, key: point if name == "draw" else None
        # Every site contributes three instructions when present. Node 2 runs
        # twice and shares its operator with 6. The other groups tie, including
        # a numeric operator and a spelling with the same printed form.
        operators = {1: None, 2: "+", 3: "-", 4: 13, 5: "13", 6: "+"}
        for run, keys in enumerate(((5, 3), (7, 2), (4, 6), (2, 1)), 1):
            raw = self.receipt(run, size=3)
            for site, key in zip(raw["sites"], keys):
                site["id"] = key
                if key in operators:
                    site.update(op="binary", operator=operators[key])
                else:
                    site.update(op="branch")
            costs.record(history.record(raw))
        row, = history(group="origin")["hotspots"]
        best = dict(op="binary", operator="+", nodes=2, total=9, mean=2.25)
        self.assertEqual(costs.at(row, limit=1)["nodes"][0]["total"], 6)
        self.assertEqual(costs.operations(row, limit=1), dict(operations=[best], remainder=15))
        tied = dict(op="binary", nodes=1, total=3, mean=0.75)
        items = [best, tied, dict(tied, operator=13), dict(tied, operator="-"),
                 dict(tied, operator="13"), dict(tied, op="branch")]
        self.assertEqual(costs.operations(row), dict(operations=items[:3], remainder=9))
        self.assertEqual(costs.operations(row, limit=128), dict(operations=items, remainder=0))

    def test_metric_ties_and_zero_work(self):
        raw = self.receipt(timed=True)
        # One graph operation did not call anything. Never list it in a calls
        # ranking, even when the generator emitted it before the actual call.
        raw["sites"][0]["calls"] = 0
        raw["totals"]["calls"] -= 1
        history = FrameWindow(origins=self.maps)
        history.record(raw)
        for sort, expected in ((None, [(2, 30), (1, 10)]), ("instructions", [(2, 3), (1, 1)]),
                               ("objects", [(1, 1), (2, 1)]), ("allocated", [(2, 12), (1, 4)]),
                               ("calls", [(2, 1)])):
            costs = NodeCosts(origins=self.maps, sort=sort)
            costs.record(raw)
            row, = history(group="origin", sort=sort)["hotspots"]
            nodes = costs.at(row)["nodes"]
            self.assertEqual([(n["id"], n["total"]) for n in nodes], expected)
            groups = costs.operations(row)
            self.assertEqual(groups["remainder"], 0)
            self.assertEqual([g["total"] for g in groups["operations"]], [n for _, n in expected])
        for sort in ("peak", "live", "instructions/sec", []):
            with self.assertRaises(ValueError):
                NodeCosts(origins=self.maps, sort=sort)
        with self.assertRaises(ValueError):
            NodeCosts(origins=self.maps, sort="time").record(self.receipt())
        with self.assertRaises(ValueError):
            NodeCosts(origins=None)

    def test_rejects_incomplete_or_changed_receipts_atomically(self):
        second = generator_map("b" * 64, 1)
        costs = NodeCosts(origins={"scene.hvb": (self.bound, second)})
        for query in (costs.at, costs.operations):
            with self.assertRaises(ValueError):
                query({})
        costs.record(self.receipt())
        for change in (lambda r: r.update(pid=28), lambda r: r.update(generation=2),
                       lambda r: r.update(run=1), lambda r: r.update(run=3),
                       lambda r: r.update(truncated=True), lambda r: r.update(status="fault"),
                       lambda r: r.update(unresolved_graphs=["sky.hvb"]),
                       lambda r: r["sites"][1].update(id=1),
                       lambda r: r["sites"][1].update(op="call"),
                       lambda r: r["sites"][0].update(operator="-"),
                       lambda r: r["sites"][0].update(operator=True),
                       lambda r: r["sites"][1].pop("op"),
                       lambda r: r["totals"].update(allocated_objects=0),
                       lambda r: r.pop("graph_digests"),
                       lambda r: r["graph_digests"].update({"scene.hvb": second.digest}),
                       lambda r: r["graph_digests"].update({"scene.hvb": "c" * 64})):
            bad = self.receipt(2)
            change(bad)
            with self.assertRaises(ValueError):
                costs.record(bad)
        with self.assertRaises(ValueError):
            costs.record(self.receipt(2, timed=True))
        costs.record(self.receipt(2))
        row = dict(file="scene.hvb", function="draw", path="tools/draw.py",
                   helper="pixels", line=23, total=8, mean=4)
        self.assertEqual(costs.at(row)["total"], 8)

    def test_node_storage_limits(self):
        costs = NodeCosts(origins=self.maps)
        with patch("hive.frames._MAX_NAMES", 70):
            with self.assertRaisesRegex(ValueError, "history limit"):
                costs.record(self.receipt())
        with patch("hive.frames._MAX_SITES", 6):
            # Each frame fits individually. Across the batch, all seven
            # distinct positive-cost IDs cannot fit in this test budget.
            self.bound.locate.side_effect = lambda f, k: dict(
                path="tools/draw.py", helper="pixels", line=23)
            for run in (1, 2):
                raw = self.receipt(run)
                raw["sites"][0]["id"] = run * 2 + 1
                raw["sites"][1]["id"] = run * 2 + 2
                costs.record(raw)
            raw = self.receipt(3)
            raw["sites"][0]["id"] = 7
            raw["sites"][1]["id"] = 8
            with self.assertRaisesRegex(ValueError, "history limit"):
                costs.record(raw)
        for run in range(3, 121):
            costs.record(self.receipt(run))
        with self.assertRaisesRegex(ValueError, "120"):
            costs.record(self.receipt(121))


class Windows(unittest.TestCase):
    def test_both_rankings_reconcile_independently(self):
        history = FrameWindow()
        for generation, size in ((1, (1 << 53) + 1), (2, 1)):
            for run in (1, 2):
                history.record(frame(run, generation, size=size, timed=False))
        result = history(group="file", limit=1, budget_ms=1, paired=True)
        for view, size in ((result["previous"], (1 << 53) + 1), (result, 1)):
            # Scene includes two functions. Sky and the Ny file are below
            # the limit and the single VM instruction has no source.
            self.assertEqual(view["total"], 2 * (size + 15))
            self.assertEqual(view["hotspots"][0]["total"], 2 * (size + 7))
            self.assertEqual((view["remainder"], view["unattributed"]), (14, 2))
            self.assertTrue(view["truncated"])
            self.assertEqual(view["missed_total"], size + 15)
            self.assertEqual(view["missed_hotspots"][0]["total"], size + 7)
            self.assertEqual((view["missed_remainder"], view["missed_unattributed"]), (7, 1))
        for group in ("file", "function", "target"):
            full = history(group=group, budget_ms=3)
            for view in (full, full["previous"]):
                self.assertFalse(view["truncated"])
                self.assertEqual(view["remainder"], 0)
                self.assertEqual(view["missed_remainder"], 0)
                self.assertEqual(view["missed_total"], 0)
                self.assertEqual(view["total"], view["unattributed"] +
                                 sum(row["total"] for row in view["hotspots"]))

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

    def test_inclusive_run_selection(self):
        history = FrameWindow()
        for generation, sizes in ((1, [14, 20, 9, 40]), (2, [13, 31, 8, 41])):
            for run, size in enumerate(sizes, 41):
                receipt = history.record(frame(run, generation, size=size))
        whole = receipt(paired=True, sort="instructions")
        peak = whole["paired"]["groups"]["added"]["hotspots"][0]
        self.assertEqual((peak["max_run"], peak["max"]), (42, 11))
        options = dict(frames=1, end_run=peak["max_run"], paired=True, sort="instructions")
        focused = receipt(**options)
        for view in (focused, focused["previous"]):
            self.assertEqual((view["first_run"], view["last_run"], view["frames"]), (42, 42, 1))
        self.assertEqual(focused["changes"], [dict(file="scene.hvb", function="draw",
                                                    before=23, after=34, delta=11)])
        self.assertEqual(focused["paired"]["groups"]["added"]["total"], 11)
        context = history(frames=3, end_run=43, paired=True, budget_ms=42)
        self.assertEqual((context["first_run"], context["last_run"], context["missed"]), (41, 43, 1))
        self.assertEqual(context["paired"]["metrics"]["instructions"]["mean"], 3)
        self.assertEqual(history(frames=120, end_run=41)["frames"], 1)
        self.assertEqual(receipt(paired=True, sort="instructions"), whole)
        history.record(frame(1, 3))
        self.assertEqual(receipt(**options), focused)

    def test_run_selection_refuses_missing_endpoints(self):
        history = FrameWindow()
        for run in range(1, 122):
            history.record(frame(run))
        for run in (True, False, 0, -1, 2.0, "2"):
            with self.assertRaisesRegex(ValueError, "end_run"):
                history(end_run=run)
        for run in (1, 122):
            with self.assertRaisesRegex(ValueError, "generation 1 .*2[.][.]121"):
                history(end_run=run)
        history.record(frame(1, 2))
        history.record(frame(2, 2))
        for paired in (False, True):
            with self.assertRaisesRegex(ValueError, "run 1 .*generation 1"):
                history(end_run=1, paired=paired)
        self.assertEqual(history(end_run=1, compare=False)["last_run"], 1)
        with self.assertRaisesRegex(ValueError, "identical run numbers"):
            history(end_run=2, frames=2, paired=True)
        self.assertEqual(history(end_run=2, frames=1, paired=True)["previous"]["first_run"], 2)
        with self.assertRaisesRegex(ValueError, "generation 2"):
            history(end_run=3)

    def test_run_selection_limits_diagnostics_and_chooses_the_selected_mode(self):
        history = FrameWindow()
        history.record(frame(5, timed=False))
        history.record(dict(frame(6), truncated=True))
        history.record(frame(7))
        self.assertEqual(history(end_run=5)["metric"], "instructions")
        self.assertEqual(history(frames=1, end_run=7)["metric"], "ns")
        with self.assertRaisesRegex(ValueError, "run 6"):
            history(frames=1, end_run=6)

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

    def test_paired_deltas_and_crossings(self):
        history = FrameWindow()
        for gen, sizes, times in ((1, (15, 7, 11, 20), (8, 9, 11, 20)),
                                  (2, (11, 7, 16, 17), (8, 11, 10, 20))):
            for run, (size, ms) in enumerate(zip(sizes, times), 2):
                raw = frame(run, gen, size=size, timed=False)
                raw["boundary"]["elapsed_ns"] = ms * 1_000_000
                receipt = history.record(raw)
        result = receipt(paired=True, budget_ms=10)
        paired = result.pop("paired")
        self.assertEqual(result, history(budget_ms=10))
        self.assertEqual(history(paired=False), history())
        self.assertEqual((result["missed"], result["previous"]["missed"]), (2, 2))
        self.assertEqual(paired["budget"], dict(met_both=1, missed_both=1, newly_missed=1, recovered=1))
        self.assertEqual(paired["frames"], 4)
        metrics = paired["metrics"]
        self.assertEqual(metrics["instructions"], dict(
            min=-4, max=5, min_run=2, max_run=4, p50=-3, p95=5, p99=5, mean=-0.5,
            lower=2, equal=1, higher=1))
        self.assertEqual(metrics["elapsed_ns"]["p50"], 0)
        self.assertEqual(metrics["elapsed_ns"]["min"], -1_000_000)
        self.assertNotIn("ns", metrics)
        self.assertEqual(metrics["calls"]["min_run"], 2)  # Earliest tied run.
        draw = dict(file="scene.hvb", function="draw")
        self.assertEqual(paired["groups"]["added"]["hotspots"],
                         [dict(draw, total=5, runs=1, max=5, max_run=4)])
        self.assertEqual(paired["groups"]["saved"]["hotspots"],
                         [dict(draw, total=7, runs=2, max=4, max_run=2)])
        self.assertEqual(metrics.keys(), result["metrics"].keys())
        for field, stats in metrics.items():
            self.assertEqual(stats["mean"], result["mean_delta"][field])
            self.assertEqual(stats["lower"] + stats["equal"] + stats["higher"], 4)
        self.assertNotIn("budget", history(paired=True)["paired"])
        history.record(frame(6, generation=2, timed=False))
        self.assertEqual(receipt(paired=True, budget_ms=10)["paired"], paired)

    def test_paired_requires_matching_windows(self):
        history = FrameWindow()
        history.record(frame())
        with self.assertRaisesRegex(ValueError, "previous generation"):
            history(paired=True)
        history.record(frame(2))
        history.record(frame(generation=2))
        for frames in (1, 2):  # Different run numbers, then different lengths.
            with self.assertRaisesRegex(ValueError, "identical run numbers"):
                history(paired=True, frames=frames)
        with patch("hive.frames._MAX_GROUPS", 8):
            history.record(frame(2, generation=2))  # Only run 2 still fits.
        with self.assertRaisesRegex(ValueError, "identical run numbers"):
            history(paired=True)
        self.assertEqual(history(paired=True, frames=1)["paired"]["frames"], 1)
        for options in (dict(paired=True, compare=False), dict(paired=1), dict(paired=None)):
            with self.assertRaises(ValueError):
                history(frames=1, **options)
        history.record(frame(generation=4))
        with self.assertRaisesRegex(ValueError, "previous generation"):
            history(paired=True)

    def test_paired_groups_expose_work_that_cancels(self):
        history = FrameWindow()
        for generation in (1, 2):
            for run in range(2, 6):
                raw = frame(run, generation, timed=False)
                # Move six instructions between draw and fill on alternate
                # ticks. The frame totals and both function means stay flat.
                if run % 2 == generation - 1:
                    draw, _, fill = raw["sites"][:3]
                    draw["instructions"], fill["instructions"] = 4, 10
                history.record(raw)
        view = history(paired=True, limit=1)
        self.assertEqual(view["changes"], [])
        self.assertEqual(view["paired"]["metrics"]["instructions"]["equal"], 4)
        self.assertNotIn("paired", history())
        files = history(group="file", paired=True)["paired"]["groups"]
        for side, first in (("added", 2), ("saved", 3)):
            # Both functions tie. Order by identity and keep the first maximum.
            row = dict(file="scene.hvb", function="draw", total=12, runs=2, max=6, max_run=first)
            self.assertEqual(view["paired"]["groups"][side],
                             dict(total=24, remainder=12, groups=2, hotspots=[row]))
            # Aggregate each file within a run before measuring any movement.
            self.assertEqual(files[side], dict(total=0, remainder=0, groups=0, hotspots=[]))

    def test_paired_targets_reconcile_missing_and_unattributed_calls(self):
        history = FrameWindow()
        for generation in (1, 2):
            for run in (1, 2):
                raw = frame(run, generation)
                if generation == run:
                    for site in raw["sites"][:generation]:
                        site["target"] = "paint"
                history.record(raw)
        result = history(group="target", paired=True)
        groups = result["paired"]["groups"]
        draw = dict(file="scene.hvb", function="draw", target="paint", runs=1)
        self.assertEqual(groups["added"]["hotspots"], [dict(draw, total=2, max=2, max_run=2)])
        self.assertEqual(groups["saved"]["hotspots"], [dict(draw, total=1, max=1, max_run=1)])
        self.assertEqual(groups["unattributed"], dict(added=1, saved=2))
        net = (groups["added"]["total"] + groups["unattributed"]["added"]
               - groups["saved"]["total"] - groups["unattributed"]["saved"])
        self.assertEqual(net, result["frames"] * result["mean_delta"]["calls"])

    def test_paired_nearest_rank_and_precision(self):
        history = FrameWindow()
        for generation in (1, 2):
            for run in range(1, 122):
                delta = run - 1 if generation == 2 else 0
                history.record(frame(run, generation, size=2**54 + delta))
        result = history(paired=True, group="target")
        self.assertEqual(result["first_run"], 2)
        self.assertEqual(result["paired"]["metrics"]["instructions"], dict(
            min=1, max=120, min_run=2, max_run=121, p50=60, p95=114, p99=119,
            mean=60.5, lower=0, equal=0, higher=120))
        self.assertEqual(result["paired"]["metrics"]["ns"]["min"], 10)

    def test_call_targets(self):
        history = FrameWindow()
        for run in (1, 2):
            raw = frame(run, node=run * 10)
            for row in raw["sites"]:
                row["target"] = "shade"
            measured = history.record(raw)
        # A target spelling alone cannot distinguish callers, and a target
        # on a host or VM row cannot establish a graph identity.
        draw = dict(file="scene.hvb", function="draw", target="shade")
        view = measured(group="target", budget_ms=1)
        self.assertEqual((view["metric"], view["group"]), ("calls", "target"))
        self.assertEqual(view["hotspots"], [
            dict(draw, total=4, mean=2), dict(draw, function="fill", total=2, mean=1),
            dict(draw, file="sky.hvb", total=2, mean=1)])
        self.assertEqual(view["missed_hotspots"][0], dict(draw, total=2, mean=2))
        self.assertEqual((view["unattributed"], view["missed_unattributed"]), (4, 2))
        self.assertEqual(view, measured(group="target", sort="calls", budget_ms=1))
        self.assertTrue(measured(group="target", limit=1)["truncated"])
        for sort in ("instructions", "time", "allocated"):
            with self.assertRaisesRegex(ValueError, "calls"):
                measured(group="target", sort=sort)

        # Regenerate both call sites, switching just one target. Total VM
        # dispatches are unchanged, even though the per-target means move.
        edited = frame(generation=2, node=501)
        for row in edited["sites"][:4]:
            row["target"] = "shade"
        edited["sites"][1]["target"] = "paint"
        history.record(edited)
        result = history(group="target")
        self.assertEqual(result["previous"]["frames"], 2)
        self.assertEqual(result["mean_delta"]["calls"], 0)
        self.assertEqual(result["changes"], [
            dict(draw, target="paint", before=0, after=1, delta=1),
            dict(draw, before=2, after=1, delta=-1)])
        self.assertEqual(measured(group="target", budget_ms=1), view)

    def test_modes(self):
        history = FrameWindow()
        counts = history.record(frame(timed=False))
        self.assertEqual(counts(budget_ms=0.5)["missed"], 1)
        self.assertNotIn("ns", counts()["metrics"])
        self.assertEqual(counts()["metric"], "instructions")
        self.assertEqual(counts(sort="calls")["hotspots"][0]["total"], 2)
        targets = counts(group="target")
        self.assertEqual((targets["hotspots"], targets["unattributed"]), ([], 6))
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
        with self.assertRaisesRegex(ValueError, "call counts"):
            history(group="target")
        for options in ({}, dict(frames=1, budget_ms=20), dict(frames=1, sort="calls")):
            with self.assertRaises(ValueError):
                history(**options)
        history.record(frame(generation=2))
        with self.assertRaises(ValueError):
            history(frames=1, sort="instructions")
        with self.assertRaisesRegex(ValueError, "call counts"):
            history(frames=1, group="target")
        self.assertEqual(history(compare=False)["frames"], 1)

    def test_origin_revisions(self):
        file = "scene.hvb"
        first, second = generator_map("a" * 64, 1), generator_map("b" * 64, 50)
        history = FrameWindow(origins={file: (first, second)})
        for run in (1, 2):
            raw = frame(run, timed=False)
            raw["graph_digests"] = {file: first.digest}
            receipt = history.record(raw)
        location = dict(file=file, function="draw", path="tools/draw.py", helper="pixels", line=23)
        view = receipt(group="origin", budget_ms=1)
        self.assertEqual(view["hotspots"], [dict(location, total=26, mean=13)])
        self.assertEqual(view["missed_hotspots"], [dict(location, total=13, mean=13)])
        # One unmapped graph function, another file, Ny and VM instructions.
        self.assertEqual((view["unattributed"], view["missed_unattributed"]), (24, 12))
        self.assertNotIn("graph_digests", summary(receipt))
        self.assertNotIn("caller.py", json.dumps(view))
        self.assertNotIn("tools/draw.py", json.dumps(receipt))
        raw["sites"].clear()
        self.assertEqual(receipt(group="origin", budget_ms=1), view)

        edited = frame(generation=2, size=7, node=50, timed=False)
        edited["graph_digests"] = {file: second.digest}
        history.record(edited)
        comparison = history(group="origin", sort="allocated")
        self.assertEqual(comparison["changes"], [dict(location, before=52, after=40, delta=-12)])
        self.assertEqual(comparison["previous"]["frames"], 2)
        self.assertEqual(history(group="origin", sort="calls")["hotspots"][0]["total"], 2)

    def test_helper_ignores_moved_lines(self):
        first, second = generator_map("a" * 64, 1), generator_map("b" * 64, 50)
        history = FrameWindow(origins={"scene.hvb": (first, second)})
        def moved(name, key):
            if name == "draw":
                return dict(path="tools/draw.py", helper="pixels", line=key, via=[])
        second.locate.side_effect = moved
        for generation, bound, node in ((1, first, 1), (2, second, 50)):
            raw = frame(generation=generation, node=node, timed=False)
            raw["graph_digests"] = {"scene.hvb": bound.digest}
            history.record(raw)
        self.assertEqual(history(group="origin")["changed_groups"], 3)
        lines = history(group="origin", paired=True, sort="allocated")["paired"]["groups"]
        self.assertEqual([(r["line"], r["total"]) for r in lines["added"]["hotspots"]],
                         [(50, 40), (51, 12)])
        self.assertEqual([(r["line"], r["total"]) for r in lines["saved"]["hotspots"]], [(23, 52)])
        helpers = history(group="helper", paired=True, sort="allocated")["paired"]["groups"]
        self.assertEqual((helpers["added"]["total"], helpers["saved"]["total"]), (0, 0))
        view = history(group="helper", budget_ms=0.5)
        self.assertEqual(view["hotspots"], [dict(file="scene.hvb", function="draw",
                         path="tools/draw.py", helper="pixels", total=13, mean=13)])
        self.assertEqual(view["missed_hotspots"], view["hotspots"])
        self.assertEqual((view["unattributed"], view["changes"]), (12, []))

    def test_origin_validation(self):
        file = "scene.hvb"
        bound = generator_map("a" * 64, 1)
        for invalid in ({file: ()}, {file: (bound, bound)}, {"bad.ny": bound},
                        {file: generator_map("broken", 1)}, {}):
            with self.assertRaises(ValueError):
                FrameWindow(origins=invalid)
        with self.assertRaises(TypeError):
            FrameWindow(origins={file: object()})
        with self.assertRaisesRegex(ValueError, "origins"):
            FrameWindow().record(frame())(group="origin")
        for metadata in ({}, {"graph_digests": {file: "b" * 64}}):
            history = FrameWindow(origins={file: bound})
            receipt = history.record({**frame(), **metadata})
            with self.assertRaisesRegex(ValueError, "digest"):
                receipt(group="origin")
            for group in ("file", "function", "target"):
                self.assertEqual(receipt(group=group)["frames"], 1)
        bound.locate.assert_not_called()
        # A selected map that has no matching file in the capture is harmless.
        other = FrameWindow(origins={"other/scene.hvb": bound}).record(frame())
        self.assertEqual(other(group="origin")["unattributed"], other["totals"]["ns"])
        # Oversized generator groups must leave the base measurements usable.
        history = FrameWindow(origins={file: bound})
        with patch("hive.frames._MAX_GROUPS", 5):
            measured = history.record(dict(frame(), graph_digests={file: bound.digest}))
            self.assertEqual(measured()["frames"], 1)
            with self.assertRaisesRegex(ValueError, "history limit"):
                measured(group="origin")

    def test_counter_precision(self):
        history = FrameWindow()
        history.record(frame(size=2**53))
        history.record(frame(generation=2, size=2**53 + 1))
        result = history(sort="instructions")
        self.assertEqual(result["mean_delta"]["instructions"], 1)
        self.assertEqual(result["changes"][0]["delta"], 1)
        groups = history(sort="instructions", paired=True)["paired"]["groups"]
        self.assertEqual(groups["added"]["total"], 1)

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

    def test_target_limits(self):
        # Five function groups fit twice. One extra target in each frame
        # forces eviction, even when two graph sites share that target.
        history = FrameWindow()
        with patch("hive.frames._MAX_GROUPS", 10):
            for run in (1, 2):
                raw = frame(run)
                for row in raw["sites"][:2]:
                    row["target"] = "shade"
                history.record(raw)
            self.assertEqual(history(group="target")["frames"], 1)
        with patch("hive.frames._MAX_NAMES", 128):
            raw = frame(3)
            raw["sites"][0]["target"] = "é" * 40
            with self.assertRaisesRegex(ValueError, "history limit"):
                history.record(raw)(frames=1, group="target")
            raw["run"] = 4
            raw["sites"][0]["calls"] = 0
            raw["totals"]["calls"] -= 1
            untaken = history.record(raw)(frames=1, group="target")
            self.assertEqual((untaken["groups"], untaken["unattributed"]), (0, 5))


if __name__ == "__main__":
    unittest.main()
