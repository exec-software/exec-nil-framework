#!/usr/bin/env python3
"""Check VM timing, logical allocation sites and typed faults by stable graph ID."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import Graph, Source, module, record
from hive.profile import by_function, capture, compare, rank, read
from live_rerun import raises


def measured(graph):
    return module("reported") + record("Measured", code="i32") + bytes(graph)


def counted(handler=None):
    g = Graph()
    n = g.cell(0)

    def forwarded():
        g.attempt(lambda: g.raise_(g.struct("Measured", code=1)),
                  [(handler, lambda _: g.rethrow())])

    def run():
        g.break_if(n.read() >= 3)
        g.scope(lambda: g.owned("i32", 4))
        g.attempt(forwarded, [("Measured", lambda fault: n.store(n.read() + fault.field("code")))])

    g.loop(run)
    # The scoped buffers are gone. A separate array remains at the final snapshot.
    g.print(g.array(2, 4, kind="i32")[0])
    g.print("activity-must-stay-private")
    g.print(n.read())
    g.ret(0)
    return measured(g)


def typed():
    return counted("Measured")


def failed():
    g = Graph()
    g.print(9 // g.cell(0).read())
    g.ret(0)
    return bytes(g)


def fault():
    g = Graph()
    g.raise_(g.struct("Measured", code=12))
    return measured(g)


def pure():
    g = Graph()
    g.print(g(7) * 6)
    g.ret(0)
    return bytes(g)


def guarded_calls(limit):
    accept = Graph("accept", ["candidate"], result="bool")
    accept.ret(accept.args[0] >= 0)
    g = Graph()
    threshold = g(limit)
    cursor = g.cell(0)

    def step():
        i = cursor.read()
        g.break_if(i >= 5)
        accepted = g.all_of(i < threshold, lambda: g.call("accept", i))
        g.print(accepted.select(1, 0))
        cursor.store(i + 1)

    g.loop(step)
    g.ret(0)
    return bytes(accept) + bytes(g)


def check_calls(ranking, expected):
    # The print operation dispatches println every trip. The deferred call
    # dispatches only below the threshold. Exclude the synthetic VM entry.
    assert ranking["sort"] == "calls"
    rows = [(s["id"], s["op"], s.get("target"), s["calls"]) for s in ranking["sites"]]
    calls = [(9, "call", "accept", expected)] if expected else []
    assert rows == [(17, "print", None, 5), *calls], rows


def check_call_diff(diff):
    assert diff["metric"] == "calls" and diff["delta"] == -3, diff
    change, = diff["changes"]
    assert (change["function"], change["id"], change["before"], change["after"],
            change["delta"]) == ("main", 9, 3, 0, -3), change


def check_counts_only(timed, counts):
    """Dropping clock reads must preserve every other counter at every site."""
    assert timed.get("timing", True) is True and rank(timed)["sort"] == "time"
    assert counts["timing"] is False and rank(counts)["sort"] == "instructions"
    assert counts["untimed_instructions"] == counts["totals"]["instructions"] > 0
    assert counts["schema"] == timed["schema"]
    assert counts["status"] == timed["status"] and counts["exit_code"] == timed["exit_code"]

    def without_time(row):
        assert "ns" in row
        return {k: v for k, v in row.items() if k != "ns"}

    assert counts["totals"] == without_time(timed["totals"])
    assert counts["sites"] == [without_time(site) for site in timed["sites"]]
    assert compare(timed, counts)["delta"] == 0
    assert by_function(timed)["metric"] == "ns"
    assert by_function(counts)["metric"] == "instructions"
    assert by_function(counts, before=timed)["functions"] == []
    for action in (lambda: rank(counts, sort="time"),
                   lambda: by_function(timed, before=counts, sort="time"),
                   lambda: compare(counts, counts, sort="time"),
                   lambda: compare(timed, counts, sort="time"),
                   lambda: compare(counts, timed, sort="time")):
        try:
            action()
        except ValueError as exc:
            assert "timing" in str(exc)
            continue
        raise AssertionError("time ranking requires a timed profile")


def function_groups():
    # A regeneration changes graph IDs, moves work between functions, and
    # leaves two functions with the same spelling in different files.
    def frame(*rows):
        return dict(schema="nil.frame-profile.v1", status="completed", exit_code=0,
                    truncated=False, timing=False, untimed_instructions=18,
                    totals={"instructions": 18},
                    sites=[dict(file=f, line=i, function=name, id=node, instructions=n)
                           for i, (f, name, node, n) in enumerate(rows, 1)])

    before = frame(("b.hvb", "draw", 1, 6), ("a.hvb", "draw", 1, 1),
                   ("a.hvb", "draw", 2, 5), ("a.hvb", "sky", 1, 3),
                   ("host.ny", None, None, 2), ("<vm>", None, None, 1))
    after = frame(("b.hvb", "draw", 14, 4), ("a.hvb", "draw", 20, 6),
                  ("a.hvb", "lake", 11, 3), ("host.matrix", None, None, 5))
    hot = by_function(before, limit=1)
    assert hot["functions"] == [dict(file="a.hvb", function="draw", instructions=6)]
    assert hot["total"] == 3 and hot["truncated"] and hot["instructions"] == 18
    assert hot["unattributed"] == {"instructions": 3}
    diff = by_function(after, before=before)
    assert diff["delta"] == 0 and not diff["truncated"]
    assert diff["unattributed"] == dict(before=3, after=5, delta=2)
    assert diff["functions"] == [
        dict(file="a.hvb", function="lake", before=0, after=3, delta=3),
        dict(file="a.hvb", function="sky", before=3, after=0, delta=-3),
        dict(file="b.hvb", function="draw", before=6, after=4, delta=-2),
    ]
    for bad in (dict(before, truncated=True), dict(before, unresolved_graphs=["a.hvb"]),
                dict(before, sites=before["sites"][:-1]), rank(before),
                frame(("a.hvb", "draw", 1, 4), ("a.hvb", "draw", 1, 14)),
                dict(before, schema="nil.profile.v1")):
        with raises(ValueError):
            by_function(after, before=bad)
    with raises(ValueError):
        by_function(before, sort="live")
    with raises(ValueError):
        by_function(before, limit=129)


def offline_calls(profiler, root, env):
    def run(*args, status=0):
        result = subprocess.run([profiler, *args], cwd=root, env=env, capture_output=True, timeout=45)
        assert result.returncode == status, (result.stdout, result.stderr)
        return json.loads(result.stderr if status else result.stdout)

    source = root / "calls.hvb"
    before, after = root / "before.json", root / "after.json"
    options = ("--sort", "calls", "--function", "main")
    for limit, path in ((3, before), (0, after)):
        source.write_bytes(guarded_calls(limit))
        check_calls(run(source, "--save", path, *options), limit)
        source.unlink()
        check_calls(run("--read", path, *options), limit)
    check_call_diff(run("--read", after, "--compare", before, *options))
    targets = run("--read", before, "--by-target")
    assert targets["calls"] == 3 and targets["targets"] == [{"target": "accept", "calls": 3}]
    assert run("--read", before, "--by-target", "--function", "accept")["targets"] == []
    change, = run("--read", after, "--compare", before, "--by-target")["targets"]
    assert change == {"target": "accept", "before": 3, "after": 0, "delta": -3}
    run("--read", before, "--by-target", "--sort", "time", status=2)

    # Include print dispatches even though they have no graph target.
    grouped = ("--by-function", "--sort", "calls")
    hot = run("--read", before, *grouped)
    assert hot["schema"] == "nil.profile-functions.v1"
    assert hot["functions"] == [dict(file="calls.hvb", function="main", calls=8)]
    assert hot["calls"] == 8 + hot["unattributed"]["calls"]
    diff = run("--read", after, "--compare", before, *grouped)
    assert diff["functions"] == [dict(file="calls.hvb", function="main", before=8, after=5, delta=-3)]
    for flags in (("--summary",), ("--sort", "peak"), ("--by-target",),
                  ("--function", "main"), ("--graph-only",)):
        run("--read", before, "--by-function", *flags, status=2)
    with raises(ValueError):
        by_function(dict(read(before), memory={"site_limit_reached": True}))

    # Save a counts-only capture, then remove its source to exercise the
    # offline default ranking and mixing modes for non-time comparisons.
    source.write_bytes(guarded_calls(3))
    counts = root / "counts.json"
    assert "--counts-only" in run(source, "--counts-only", "--sort", "time", status=2)["error"]
    result = run(source, "--counts-only", "--save", counts)
    assert result["sort"] == "instructions"
    source.unlink()
    assert run("--read", counts) == result
    check_counts_only(read(before), read(counts))
    check_calls(run("--read", counts, *options), 3)
    check_call_diff(run("--read", after, "--compare", counts, *options))
    for inputs in (("--read", counts), ("--read", before, "--compare", counts),
                   ("--read", counts, "--compare", before)):
        assert "timing" in run(*inputs, "--sort", "time", status=2)["error"]

    # Earlier v1 captures lack this counter. Existing metrics stay readable,
    # but a missing measurement must never look like zero executed calls.
    original = json.loads(before.read_bytes())
    assert original["schema"] == "nil.profile.v1"
    assert original["totals"]["calls"] == sum(s["calls"] for s in original["sites"])
    legacy = root / "legacy.json"
    del original["totals"]["calls"]
    for site in original["sites"]:
        del site["calls"]
    legacy.write_text(json.dumps(original), encoding="utf-8")
    assert "call counts" in run("--read", legacy, "--by-target", status=2)["error"]
    assert "call counts" in run("--read", legacy, *grouped, status=2)["error"]
    assert run("--read", legacy, "--sort", "instructions")["total"] > 0
    for inputs in (("--read", legacy), ("--read", after, "--compare", legacy),
                   ("--read", legacy, "--compare", before)):
        message = run(*inputs, "--sort", "calls", status=2)["error"]
        assert "call counts" in message and "new profile" in message, message


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter", "profiler"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    function_groups()
    profiler = args.profiler.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="hive profile ") as directory:
        root = Path(directory).resolve()
        paths = {}
        for build in (counted, pure, failed, fault, typed):
            paths[build] = path = root / (build.__name__ + ".hvb")
            path.write_bytes(build())
        env = {k: v for k, v in os.environ.items()
               if k not in ("NIL_SDK", "NIL_MEMORY_PROFILE", "PYTHONPATH")}
        saved = root / "capture.json"
        offline_calls(profiler, root, env)

        def profile(build, order, limit=5, *, status="completed", save=False):
            inputs = ["--read", saved] if build is None else [paths[build]]
            if save:
                inputs.extend(["--save", saved])
            run = subprocess.run([profiler, *inputs, "--sort", order, "--limit", str(limit)],
                                 cwd=root, env=env, capture_output=True, timeout=45)
            assert run.returncode == (0 if status == "completed" else 1), (run.stdout, run.stderr)
            assert b"activity-must-stay-private" not in run.stdout + run.stderr
            result = json.loads(run.stdout)
            assert result["status"] == status, result
            if status == "completed":
                assert result["exit_code"] == 0
            sites = result["sites"]
            assert len(sites) == min(result["total"], limit)
            assert result["truncated"] == (result["total"] > limit)
            for item in sites:
                for field in ("ns", "instructions", "calls", "raises", "rethrows", "errors", "runtime_errors",
                              "allocated_bytes", "allocated_objects", "peak_bytes", "live_bytes"):
                    assert type(item[field]) is int and item[field] >= 0, item
                assert item["errors"] == item["raises"] + item["rethrows"] + item["runtime_errors"]
            return sites

        # Match source locations independently of the profiler's mapping.
        source = Source(paths[counted], assembler=args.assembler.resolve(strict=True))
        lines = {node["id"]: node["offset"] + 1 for node in source.nodes("main")}
        sites = profile(counted, "errors", save=True)
        check_counts_only(read(saved), capture(paths[counted], profiler=profiler, counts_only=True))
        for op, key, field in (("raise", 12, "raises"), ("rethrow", 14, "rethrows")):
            site, = [x for x in sites if x.get("op") == op]
            assert (site["function"], site["id"], site["line"]) == ("main", key, lines[key]), site
            assert site[field] == site["errors"] == 3 and site["instructions"] >= 3, site

        # Named handlers can lower a rethrow to a VM raise. Keep the source event.
        typed_sites = profile(typed, "errors")
        assert [(item["op"], item["raises"], item["rethrows"]) for item in typed_sites] == [
            ("raise", 3, 0), ("rethrow", 0, 3)]
        assert profile(pure, "errors") == []
        assert profile(pure, "allocated") == []
        assert profile(pure, "live") == []

        # Re-rank the complete capture without a graph file or another run.
        assert b"activity-must-stay-private" not in saved.read_bytes()
        paths[counted].unlink()
        assert profile(None, "errors") == sites
        # Three distinct lifetimes at a single site must not be added into its peak.
        owned, = profile(None, "allocated", 1)
        assert (owned["id"], owned["op"], owned["line"]) == (8, "owned", lines[8]), owned
        assert (owned["allocated_objects"], owned["allocated_bytes"],
                owned["peak_bytes"], owned["live_bytes"]) == (3, 48, 16, 0), owned
        assert profile(None, "peak", 1)[0]["id"] == 8
        array, = profile(None, "live", 1)
        assert (array["id"], array["line"], array["live_bytes"]) == (25, lines[25], 8), array
        for sort, metric, expected in (("live", "live_bytes", 8), ("allocated", "allocated_bytes", 56),
                                       ("objects", "allocated_objects", 4), ("errors", "errors", 6)):
            group, = by_function(read(saved), sort=sort)["functions"]
            assert group["function"] == "main" and group[metric] == expected, group

        for order, field in (("time", "ns"), ("instructions", "instructions")):
            sites = profile(pure, order, 64)
            values = [x[field] for x in sites]
            assert sum(values) > 0 and values == sorted(values, reverse=True), sites
            multiply, = [x for x in sites if x.get("id") == 3]
            assert multiply["op"] == "binary" and multiply["instructions"] > 0
            assert multiply["operator"] == "*"
        divide, = profile(failed, "errors", 1, status="error")
        assert (divide["id"], divide["op"], divide["runtime_errors"]) == (5, "binary", 1), divide
        uncaught, = profile(fault, "errors", 1, status="fault")
        assert (uncaught["id"], uncaught["op"], uncaught["raises"]) == (3, "raise", 1), uncaught
        assert uncaught["errors"] == 1 and uncaught["runtime_errors"] == 0, uncaught

        # Reuse the inline fixtures. A host location stays a line, and the
        # inline graph keeps its identity even when called by another language.
        from inline import PAGES, fragment
        binary = root / "parts/graph core.hvb"
        binary.parent.mkdir()
        binary.write_bytes(fragment())
        for extension, parts in PAGES.items():
            page = root / ("host." + extension)
            page.write_text("".join(parts), encoding="utf-8")
            run = subprocess.run([profiler, page, "--limit", "128"], cwd=root, env=env,
                                 check=True, capture_output=True, timeout=45)
            sites = json.loads(run.stdout)["sites"]
            assert any(i["file"] == page.name and i["line"] > 0 and i["id"] is None for i in sites)
            assert any(i["file"] == "parts/graph core.hvb" and i["function"] == "lift"
                       and i.get("target") == "offset" and i["id"] and i["calls"] == 1
                       for i in sites), sites

        expected = saved.read_bytes()
        compared = subprocess.run([profiler, "--read", saved, "--compare", saved],
                                  cwd=root, env=env, capture_output=True, check=True, timeout=45)
        summary = json.loads(compared.stdout)
        assert summary["metric"] == "instructions" and summary["delta"] == 0
        assert summary["changes"] == [] and summary["before"] > 0
        for arguments in ([paths[pure], "--save", saved], ["--read", saved, "--limit", "0"],
                          [paths[pure], "--compare", saved],
                          ["--read", saved, "--", "unexpected"], ["--read", paths[pure]]):
            rejected = subprocess.run([profiler, *arguments], cwd=root, env=env,
                                      capture_output=True, timeout=45)
            assert rejected.returncode == 2 and not rejected.stdout
            assert "error" in json.loads(rejected.stderr)
        assert saved.read_bytes() == expected


if __name__ == "__main__":
    main()
