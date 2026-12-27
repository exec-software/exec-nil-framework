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


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter", "profiler"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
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
                for field in ("ns", "instructions", "raises", "rethrows", "errors", "runtime_errors",
                              "allocated_bytes", "allocated_objects", "peak_bytes", "live_bytes"):
                    assert type(item[field]) is int and item[field] >= 0, item
                assert item["errors"] == item["raises"] + item["rethrows"] + item["runtime_errors"]
            return sites

        # Match source locations independently of the profiler's mapping.
        source = Source(paths[counted], assembler=args.assembler.resolve(strict=True))
        lines = {node["id"]: node["offset"] + 1 for node in source.nodes("main")}
        sites = profile(counted, "errors", save=True)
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
                       and i.get("target") == "offset" and i["id"] for i in sites), sites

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
