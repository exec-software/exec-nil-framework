"""Run a trusted NIL program once and rank its source locations offline."""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from .editor import Source, _sdk_root


SCHEMA = "nil.profile.v1"
SORTS = {"time": "ns", "instructions": "instructions", "allocated": "allocated_bytes",
         "objects": "allocated_objects", "live": "live_bytes", "peak": "peak_bytes",
         "errors": "errors", "raises": "raises", "rethrows": "rethrows"}
_WORK = ("ns", "instructions", "raises", "rethrows", "runtime_errors", "errors")
_HEAP = ("allocated_bytes", "allocated_objects", "live_bytes", "peak_bytes")
_MAX_REPORT = 64 * 1024 * 1024


def _read(path):
    with Path(path).open("rb") as stream:
        data = stream.read(_MAX_REPORT + 1)
    if len(data) > _MAX_REPORT:
        raise ValueError("profile exceeds 64 MiB")
    return json.loads(data)


def _sdk_tools(profiler):
    if profiler is None:
        sdk = _sdk_root()
        directory = sdk / "build/bin" if (sdk / "build/bin").is_dir() else sdk
        profiler = directory / ("nilprofile.exe" if os.name == "nt" else "nilprofile")
    profiler = Path(profiler).resolve(strict=True)
    tools = profiler.parent
    roots = [tools, tools.parent, tools.parent.parent]
    stdlib = next((p for root in roots for p in (root / "nilstd/src", root / "nilstd")
                   if p.is_dir()), None)
    return profiler, tools, stdlib


class _Sources:
    """Use one graph index per file. Never serialize program values."""

    def __init__(self, entry, assembler, stdlib, started):
        self.root = entry.parent
        self.assembler, self.stdlib, self.started = assembler, stdlib, started
        self.cache = {}
        self.unresolved = []

    def _load(self, file):
        if not file:
            return "<vm>", {}
        path = Path(file).resolve()
        try:
            name = path.relative_to(self.root).as_posix()
        except ValueError:
            try:
                name = "nilstd/" + path.relative_to(self.stdlib).as_posix() if self.stdlib else file
            except ValueError:
                name = file
        nodes = {}
        if path.suffix.lower() == ".hvb":
            try:
                # A guest may write its own sources. Keep line numbers in
                # that case, without inventing IDs for an older image.
                def check():
                    stat = path.stat()
                    if max(stat.st_mtime_ns, stat.st_ctime_ns) >= self.started:
                        raise ValueError("changed source")
                check()
                graph = Source(path, assembler=self.assembler)
                check()
                # A lowered branch can emit instructions at the beginning
                # of an arm as well as at the owning graph operation. Fold
                # both addresses into that operation, even for nested arms.
                owners = []
                for n in graph._nodes:
                    while owners and n["offset"] >= owners[-1]["end"]:
                        owners.pop()
                    line = n["offset"] + 1
                    if "id" in n:
                        owners.append(n)
                        op = n["name"][2:]
                        detail = {}
                        if op in ("binary", "unary", "call", "apply", "invoke", "method", "do_method"):
                            detail = graph._details(n)
                        nodes[line] = {"line": line, "function": n["function"],
                                       "id": n["id"], "op": op, **detail}
                    elif n["name"] == "g_region" and owners:
                        nodes[line] = nodes[owners[-1]["offset"] + 1]
            except (KeyError, OSError, ValueError, subprocess.TimeoutExpired):
                self.unresolved.append(name)
                nodes.clear()
        return name, nodes

    def location(self, file, line):
        if file not in self.cache:
            self.cache[file] = self._load(file)
        name, nodes = self.cache[file]
        return {"file": name, "line": line, "function": None, "id": None, "op": None,
                **nodes.get(line, {})}


def _merge(raw, memory, sources):
    if (memory.get("schema") != "aperture.memory.v1" or memory.get("route") != "vm"
            or memory.get("errors") or memory.get("status") == "profile_error"):
        raise RuntimeError("incomplete Aperture memory capture")
    sites = {}

    def site(row):
        location = sources.location(row["file"], row["line"])
        key = (row["file"], location["line"])
        if key not in sites:
            sites[key] = {**location, **dict.fromkeys(_WORK + _HEAP, 0)}
        return sites[key]

    for row in raw["sites"]:
        current = site(row)
        for k in ("ns", "instructions", "raises", "rethrows"):
            current[k] += row[k]
        # Typed rethrows lower to FAULT_RAISE, opaque ones to FAULT_RETHROW.
        if current["op"] == "rethrow":
            current["rethrows"] += current["raises"]
            current["raises"] = 0
        current["runtime_errors"] += row["errors"]
        current["errors"] += row["raises"] + row["rethrows"] + row["errors"]

    for row in memory["sites"]:
        current = site(row)
        for k in ("allocated_bytes", "allocated_objects", "live_bytes"):
            current[k] += row[k]
        # Separate allocation kinds at one site may peak at different times.
        # Expose an interval when a single exact peak cannot be reconstructed.
        largest = max(current["peak_bytes"], row["peak_bytes"])
        upper = current.get("peak_upper_bytes", current["peak_bytes"]) + row["peak_bytes"]
        current["peak_bytes"] = max(largest, current["live_bytes"])
        if upper > current["peak_bytes"]:
            current["peak_upper_bytes"] = upper
        else:
            current.pop("peak_upper_bytes", None)

    rows = list(sites.values())
    totals = {k: sum(row[k] for row in rows) for k in _WORK}
    totals.update(memory["totals"])
    return {"schema": SCHEMA, "status": raw["status"], "exit_code": raw["exit_code"],
            "totals": totals, "untimed_instructions": raw["untimed_instructions"],
            "memory": {"measurement": memory["measurement"], "collections": memory["collections"],
                       "site_limit_reached": memory["site_limit_reached"],
                       "excluded_sessions": memory["excluded_sessions"]},
            "unresolved_graphs": sources.unresolved, "sites": rows}


def capture(entry, *, includes=(), args=(), timeout=180, profiler=None):
    """Compile and execute a trusted entry once. Return all measured sites."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    entry = Path(entry).resolve(strict=True)
    if entry.suffix.lower() not in (".hvb", ".ny", ".matrix", ".mat"):
        raise ValueError("expected a Hivemind, Ny or Matrix entry file")
    worker, tools, stdlib = _sdk_tools(profiler)
    sources = _Sources(entry, tools / "nilassembler", stdlib, time.time_ns())
    with tempfile.TemporaryDirectory(prefix="nil-profile-") as folder:
        root = Path(folder)
        program, timing, memory = (root / n for n in ("image.nil", "time.json", "heap.json"))
        cmd = [tools / "nilcompiler", "--quiet", "--no-bundle", "--debug-info", "--emit-binary-nil"]
        for path in (*includes, entry.parent, stdlib):
            if path is not None:
                cmd.extend(("-I", path))
        env = dict(os.environ)
        env.pop("NIL_MEMORY_PROFILE", None)
        compiled = subprocess.run([*cmd, entry, "-o", program], timeout=timeout, env=env,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
        if compiled.returncode:
            raise RuntimeError("compilation failed; check the entry and imports with nilcompiler")
        env["NIL_MEMORY_PROFILE"] = str(memory)
        ran = subprocess.run([worker, "--capture", timing, program, "--", *args],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, timeout=timeout, env=env)
        if ran.returncode or not memory.is_file() or not timing.is_file():
            raise RuntimeError("VM capture failed before a complete report was available")
        return _merge(_read(timing), _read(memory), sources)


def rank(profile, *, sort="time", limit=10, graph_only=False, function=None):
    """Return a bounded view. Totals always describe the entire execution."""
    if sort not in SORTS:
        raise ValueError("unknown profile ranking")
    if type(limit) is not int or not 1 <= limit <= 128:
        raise ValueError("limit must be an integer from 1 to 128")
    if not isinstance(profile, dict) or profile.get("schema") != SCHEMA or "truncated" in profile:
        raise ValueError("expected a complete nil.profile.v1 capture from --save")
    metric = SORTS[sort]
    rows = [r for r in profile["sites"] if (not graph_only or r["id"] is not None)
            and (function is None or r["function"] == function)
            and (sort in ("time", "instructions") or r[metric] > 0)]
    rows.sort(key=lambda r: (-r[metric], r["file"], r["line"]))
    return {**profile, "sort": sort, "total": len(rows), "truncated": len(rows) > limit,
            "sites": rows[:limit]}


def _save(path, report):
    # No program output, source payloads or invocation arguments are included.
    data = json.dumps(report, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    if len(data) > _MAX_REPORT:
        raise ValueError("profile exceeds 64 MiB")
    with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        stream.write(data)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, json.dumps({"error": message}) + "\n")


def main(argv=None, *, profiler=None):
    parser = _Parser(prog="nilprofile", description=__doc__, allow_abbrev=False,
                     epilog="Pass program arguments after --. Runs trusted programs with normal file effects.")
    parser.add_argument("entry", type=Path, nargs="?", help="Hivemind, Ny or Matrix source")
    parser.add_argument("-I", dest="includes", action="append", default=[], help="add import directory")
    parser.add_argument("--save", type=Path, help="save every site to a new JSON file")
    parser.add_argument("--read", type=Path, help="rank a saved file without executing code")
    parser.add_argument("--sort", choices=SORTS, default="time", help="rank sites by this metric")
    parser.add_argument("--limit", type=int, default=10, help="show 1 to 128 sites (default 10)")
    parser.add_argument("--graph-only", action="store_true", help="only rank sites with graph IDs")
    parser.add_argument("--function", help="only rank nodes of this graph function")
    parser.add_argument("--timeout", type=float, help="seconds per compile or run (default 180)")
    argv = list(sys.argv[1:] if argv is None else argv)
    cut = argv.index("--") if "--" in argv else len(argv)
    opts = parser.parse_args(argv[:cut])
    if not 1 <= opts.limit <= 128:
        parser.error("--limit must be between 1 and 128")
    if (opts.entry is None) == (opts.read is None):
        parser.error("provide one source entry or --read")
    try:
        if opts.read is not None:
            if opts.includes or opts.save or opts.timeout is not None or cut < len(argv):
                parser.error("--read cannot take compilation or execution options")
            report = _read(opts.read)
            if not isinstance(report, dict) or not isinstance(report.get("sites"), list):
                raise ValueError("expected a saved profile")
        else:
            if opts.save is not None and os.path.lexists(opts.save):
                raise ValueError("choose a new --save file")
            report = capture(opts.entry, profiler=profiler, includes=opts.includes,
                             args=argv[cut + 1:], timeout=180 if opts.timeout is None else opts.timeout)
            if opts.save is not None:
                _save(opts.save, report)
        result = rank(report, sort=opts.sort, limit=opts.limit, graph_only=opts.graph_only,
                      function=opts.function)
        failed = result["status"] != "completed" or result["exit_code"] != 0
        print(json.dumps(result, separators=(",", ":"), allow_nan=False))
        return int(failed)
    except subprocess.TimeoutExpired:
        print(json.dumps({"error": "compilation or VM execution timed out"}), file=sys.stderr)
    except (ValueError, OSError, RuntimeError, TypeError, KeyError, OverflowError, IndexError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
