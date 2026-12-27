"""Profile a trusted NIL program, or rank and compare saved captures offline."""
from __future__ import annotations

import argparse
import hashlib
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
SORTS = {"time": "ns", "instructions": "instructions", "calls": "calls", "allocated": "allocated_bytes",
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

    def __init__(self, entry, assembler, stdlib, started, *, digests=None):
        self.root = entry.parent
        self.assembler, self.started = assembler, started
        self.stdlib = stdlib.resolve() if stdlib else None
        self.cache = {}
        self.digests = digests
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
                if self.digests is None:
                    check()
                elif path not in self.digests:
                    raise ValueError("graph is outside the checked project")
                graph = Source(path, assembler=self.assembler)
                if self.digests is None:
                    check()
                elif hashlib.sha256(bytes(graph)).hexdigest() != self.digests[path]:
                    raise ValueError("graph changed during inspection")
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
    # An older worker omits call counts. Keep that distinct from measured zero.
    measured = bool(raw["sites"]) and "calls" in raw["sites"][0]
    work = _WORK + (("calls",) if measured else ())

    def site(row):
        location = sources.location(row["file"], row["line"])
        key = (row["file"], location["line"])
        if key not in sites:
            sites[key] = {**location, **dict.fromkeys(work + _HEAP, 0)}
        return sites[key]

    for row in raw["sites"]:
        current = site(row)
        for k in ("ns", "instructions", "raises", "rethrows"):
            current[k] += row[k]
        if ("calls" in row) != measured:
            raise ValueError("incomplete call counters")
        if measured:
            current["calls"] += row["calls"]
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
    totals = {k: sum(row[k] for row in rows) for k in work}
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


FRAME_SCHEMA = "nil.frame-profile.v1"
_FRAME_FIELDS = ("ns", "instructions", "allocated_bytes", "allocated_objects", "raises", "rethrows")


class _Frame:
    """Resolve a window against its accepted image, even after an overlapping save."""

    def __init__(self, sources, event):
        self.sources = sources
        self.identity = {key: event[key] for key in ("pid", "generation", "run")}
        self.sites = {}
        self.end = None
        self.count = 0
        self.measured_calls = None

    def consume(self, event):
        if self.end is not None or any(event[k] != v for k, v in self.identity.items()):
            raise ValueError("unexpected live profile sequence")
        if self.measured_calls is None:
            self.measured_calls = "calls" in event
        if self.measured_calls != ("calls" in event):
            raise ValueError("incomplete live call counters")
        if event["event"] == "profile_end":
            self.end = event
            return
        file = event["file"]
        calls = event.get("calls")
        if self.measured_calls and (not isinstance(calls, list) or len(calls) != len(event["rows"])):
            raise ValueError("invalid live call counters")
        for i, row in enumerate(event["rows"]):
            self.count += 1
            if (self.count > 16384 or len(row) != 7 or
                    any(type(v) is not int or v < 0 for v in row)):
                raise ValueError("invalid live profile counters")
            location = self.sources.location(file, row[0])
            key = (file, location["line"])
            if key not in self.sites:
                self.sites[key] = {**location, **dict.fromkeys(_FRAME_FIELDS, 0)}
            site = self.sites[key]
            for name, value in zip(_FRAME_FIELDS, row[1:]):
                site[name] += value
            if self.measured_calls:
                if type(calls[i]) is not int or not 0 <= calls[i] <= row[2]:
                    raise ValueError("invalid live call counter")
                site["calls"] = site.get("calls", 0) + calls[i]

    def finish(self, waiting):
        if self.end is None or any(waiting[k] != v for k, v in self.identity.items()):
            raise ValueError("missing profile for live frame")
        rows = list(self.sites.values())
        for row in rows:
            if row["op"] == "rethrow":
                row["rethrows"] += row["raises"]
                row["raises"] = 0
            row["errors"] = row["raises"] + row["rethrows"]
        totals = {k: sum(row[k] for row in rows) for k in (*_FRAME_FIELDS, "errors")}
        if self.measured_calls:
            totals["calls"] = sum(row["calls"] for row in rows)
            if type(self.end["calls"]) is not int or self.end["calls"] != totals["calls"]:
                raise ValueError("live call total does not match its sites")
        return {"schema": FRAME_SCHEMA, **self.identity, "sites": rows,
                "status": "completed", "exit_code": waiting.get("exitCode", 0),
                "totals": totals, "untimed_instructions": self.end["untimed_instructions"],
                "truncated": self.end["truncated"],
                "unresolved_graphs": self.sources.unresolved}


def _check_report(report):
    if (not isinstance(report, dict) or report.get("schema") not in (SCHEMA, FRAME_SCHEMA)
            or not isinstance(report.get("sites"), list) or "sort" in report):
        raise ValueError("expected a full capture, not a ranked view")


def save(path, report):
    """Write a complete live frame or standalone capture to a new private file."""
    _check_report(report)
    _save(path, report)


def read(path):
    """Load a saved capture without executing the program or opening its sources."""
    report = _read(path)
    _check_report(report)
    return report


def _metric(profile, sort, limit):
    if sort not in SORTS:
        raise ValueError("unknown profile ranking")
    if type(limit) is not int or not 1 <= limit <= 128:
        raise ValueError("limit must be an integer from 1 to 128")
    _check_report(profile)
    if profile["schema"] == FRAME_SCHEMA and sort in ("peak", "live"):
        raise ValueError("retained and peak bytes require a standalone capture")
    if sort == "calls" and ("calls" not in profile["totals"] or
                            any("calls" not in row for row in profile["sites"])):
        raise ValueError("capture has no complete call counts; record a new profile")
    return SORTS[sort]


def rank(profile, *, sort="time", limit=10, graph_only=False, function=None):
    """Return a bounded view. Totals always describe the entire execution."""
    metric = _metric(profile, sort, limit)
    rows = [r for r in profile["sites"] if (not graph_only or r["id"] is not None)
            and (function is None or r["function"] == function)
            and (sort in ("time", "instructions") or r[metric] > 0)]
    rows.sort(key=lambda r: (-r[metric], r["file"], r["line"]))
    return {**profile, "sort": sort, "total": len(rows),
            "truncated": len(rows) > limit or profile.get("truncated", False),
            "sites": rows[:limit]}


def _index(profile, metric):
    rows = profile["sites"]
    if (profile.get("truncated") or profile.get("unresolved_graphs") or
            profile.get("site_count", len(rows)) != len(rows) or
            profile.get("memory", {}).get("site_limit_reached")):
        raise ValueError("expected complete captures with resolved graphs")
    result = {}
    total = 0
    for row in rows:
        value = row[metric]
        if type(value) is not int or value < 0:
            raise ValueError("invalid profile counter")
        total += value
        if row["id"] is None:
            continue
        key = (row["file"], row["function"], row["id"])
        if key in result:
            raise ValueError("duplicate graph identity in capture")
        if metric == "peak_bytes" and "peak_upper_bytes" in row:
            raise ValueError("some graph peaks are intervals, compare allocated or live bytes")
        result[key] = row
    # The program peak is simultaneous. Individual sites can peak at different times.
    if metric != "peak_bytes" and total != profile["totals"][metric]:
        raise ValueError("profile counters do not match the capture total")
    return result


def compare(before, after, *, sort="instructions", limit=10, function=None):
    """Rank graph changes by magnitude. Match stable IDs across byte shifts."""
    metric = _metric(before, sort, limit)
    _metric(after, sort, limit)
    if before["schema"] != after["schema"]:
        raise ValueError("compare two live frames or two standalone captures")
    old, new = _index(before, metric), _index(after, metric)
    changes = []
    for key in old.keys() | new.keys():
        file, name, node = key
        if function is not None and name != function:
            continue
        left, right = old.get(key, {}), new.get(key, {})
        previous, current = left.get(metric, 0), right.get(metric, 0)
        if current != previous:
            changes.append({"file": file, "function": name, "id": node,
                            "before_op": left.get("op"), "after_op": right.get("op"),
                            "before": previous, "after": current, "delta": current - previous})
    changes.sort(key=lambda r: (-abs(r["delta"]), r["file"], r["function"], r["id"]))
    previous, current = before["totals"][metric], after["totals"][metric]
    return {"schema": "nil.profile-diff.v1", "capture": before["schema"], "sort": sort,
            "metric": metric, "before": previous, "after": current, "delta": current - previous,
            "total": len(changes), "truncated": len(changes) > limit, "changes": changes[:limit]}


def call_targets(report, *, before=None, function=None, limit=10):
    """Group VM calls by graph target spelling, even after regeneration changes IDs."""
    def counts(profile):
        _metric(profile, "calls", limit)
        if profile["schema"] != report["schema"]:
            raise ValueError("compare two live frames or two standalone captures")
        totals = {}
        for row in _index(profile, "calls").values():
            if function is not None and row["function"] != function:
                continue
            target = row.get("target")
            if target and row["calls"]:
                totals[target] = totals.get(target, 0) + row["calls"]
        return totals

    new = counts(report)
    if before is None:
        rows = [{"target": name, "calls": count} for name, count in new.items()]
        rows.sort(key=lambda r: (-r["calls"], r["target"]))
        summary = {"calls": sum(new.values())}
    else:
        old = counts(before)
        rows = []
        for name in old.keys() | new.keys():
            previous, current = old.get(name, 0), new.get(name, 0)
            if previous != current:
                rows.append({"target": name, "before": previous, "after": current,
                             "delta": current - previous})
        rows.sort(key=lambda r: (-abs(r["delta"]), r["target"]))
        previous, current = sum(old.values()), sum(new.values())
        summary = {"before": previous, "after": current, "delta": current - previous}
    return {"schema": "nil.call-targets.v1", "capture": report["schema"], **summary,
            "total": len(rows), "truncated": len(rows) > limit, "targets": rows[:limit]}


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
    parser.add_argument("--compare", type=Path, metavar="BEFORE",
                        help="with --read AFTER, show graph deltas from BEFORE")
    parser.add_argument("--sort", choices=SORTS, help="rank by time (instructions for comparisons)")
    parser.add_argument("--limit", type=int, default=10, help="show 1 to 128 sites (default 10)")
    parser.add_argument("--graph-only", action="store_true", help="only rank sites with graph IDs")
    parser.add_argument("--by-target", action="store_true",
                        help="group call counts by the graph's target name, ignoring node IDs")
    parser.add_argument("--function", help="only rank nodes of this graph function")
    parser.add_argument("--timeout", type=float, help="seconds per compile or run (default 180)")
    argv = list(sys.argv[1:] if argv is None else argv)
    cut = argv.index("--") if "--" in argv else len(argv)
    opts = parser.parse_args(argv[:cut])
    if not 1 <= opts.limit <= 128:
        parser.error("--limit must be between 1 and 128")
    if (opts.entry is None) == (opts.read is None):
        parser.error("provide one source entry or --read")
    if opts.compare is not None and opts.read is None:
        parser.error("--compare requires --read AFTER")
    if opts.by_target and opts.sort not in (None, "calls"):
        parser.error("--by-target supports only --sort calls")
    try:
        if opts.read is not None:
            if opts.includes or opts.save or opts.timeout is not None or cut < len(argv):
                parser.error("--read cannot take compilation or execution options")
            report = read(opts.read)
        else:
            if opts.save is not None and os.path.lexists(opts.save):
                raise ValueError("choose a new --save file")
            report = capture(opts.entry, profiler=profiler, includes=opts.includes,
                             args=argv[cut + 1:], timeout=180 if opts.timeout is None else opts.timeout)
            if opts.save is not None:
                save(opts.save, report)
        if opts.by_target:
            result = call_targets(report, before=read(opts.compare) if opts.compare else None,
                                  limit=opts.limit, function=opts.function)
        elif opts.compare is not None:
            result = compare(read(opts.compare), report, sort=opts.sort or "instructions",
                             limit=opts.limit, function=opts.function)
        else:
            result = rank(report, sort=opts.sort or "time", limit=opts.limit,
                          graph_only=opts.graph_only, function=opts.function)
        failed = report["status"] != "completed" or report["exit_code"] != 0
        print(json.dumps(result, separators=(",", ":"), allow_nan=False))
        return int(failed)
    except subprocess.TimeoutExpired:
        print(json.dumps({"error": "compilation or VM execution timed out"}), file=sys.stderr)
    except (ValueError, OSError, RuntimeError, TypeError, KeyError, OverflowError, IndexError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
