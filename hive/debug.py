"""Inspect one live NIL VM stop before a graph instruction or a source line.

    probe("app.hvb", "main", 5)
    probe("app.hvb", source="math.ny", line=12)
    python -m hive.debug app.hvb --function main --node 5 --slice 8

This runs the entry program up to the first matching breakpoint. Its earlier
effects occur normally. The probe terminates the session after inspection.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading

from .editor import Source, _sdk_root


def _stop(debugger, artifact, source, line, condition, args, timeout):
    command = [debugger, "--json", "--memory-mode=safe", "run", artifact, "--", *args]
    request = {"cmd": "break", "file": str(source), "line": line, "condition": condition}
    # Confirm the breakpoint before issuing run. A batched request would run
    # the program to completion even when the VM rejects the selected line.
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors
    ) as process:
        expired = threading.Event()

        def abort():
            expired.set()
            process.kill()

        timer = threading.Timer(timeout, abort)
        timer.daemon = True
        timer.start()
        stop = breakpoint_id = None
        try:
            process.stdin.write(json.dumps(request).encode() + b"\n")
            process.stdin.flush()
            for raw in process.stdout:
                event = json.loads(raw)
                kind = event["event"]
                if kind == "error":
                    raise RuntimeError(event["message"])
                if kind == "bp_set":
                    breakpoint_id = event["id"]
                    process.stdin.write(b'{"cmd":"run"}\n{"cmd":"quit"}\n')
                    process.stdin.close()
                elif kind == "stopped":
                    stop = event
            status = process.wait()
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()
        if expired.is_set():
            raise TimeoutError(f"nildebugger timed out after {timeout}s")
        if status:
            errors.seek(0)
            message = errors.read().decode("utf-8", "replace").strip()
            raise RuntimeError(message or f"nildebugger exited with status {status}")
        if stop is None:
            raise RuntimeError(f"program ended before reaching {source} at line {line}")
        frames = stop["stack"]
        if (stop["reason"] != "breakpoint" or stop["bp_id"] != breakpoint_id
                or not frames or Path(frames[0]["file"]).resolve() != source
                or frames[0]["line"] != line):
            raise RuntimeError("debugger stopped outside the requested source location")
        return stop


def probe(entry, function=None, node=None, *, source=None, line=None, condition="",
          includes=(), args=(), timeout=30, compiler=None, debugger=None, assembler=None,
          slice_limit=None, effects=False):
    """Compile an entry point and read the first matching VM frame and stack.

    Set source to target an imported file. Specify a function and instruction
    ID for Hivemind, or a one-based line for Ny or Matrix. A condition uses
    nildebugger's scalar expression syntax. The JSON-ready result contains
    lexical locals, including named arguments. For graph stops, values maps
    decimal ID strings to the visible __hvb_N locals. The current instruction
    has yet to run, so probe a consumer to inspect its producer's result.

    With slice_limit, return just a bounded upstream slice and its visible
    values, including parameters. Region-local and unavailable values are
    absent. Bound the JSON representation of each value to 256 bytes.
    """
    entry = Path(entry).resolve(strict=True)
    source = entry if source is None else Path(source).resolve(strict=True)
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    sdk = _sdk_root()
    tools = sdk / "build/bin" if (sdk / "build/bin").is_dir() else sdk
    compiler = compiler or tools / "nilcompiler"
    debugger = debugger or tools / "nildebugger"
    graph = focus = None
    if effects and slice_limit is None:
        raise ValueError("effects requires slice_limit")
    if slice_limit is not None and source.suffix.lower() != ".hvb":
        raise ValueError("a graph slice requires Hivemind source")
    if source.suffix.lower() == ".hvb":
        if not function or type(node) is not int or node <= 0 or line is not None:
            raise ValueError("Hivemind requires a function and a positive node ID")
        graph = Source(source, compiler=compiler, assembler=assembler)
        record = next((n for n in graph.nodes(function) if n["id"] == node), None)
        if record is None:
            raise KeyError(f"unknown node {node} in {function}")
        line = record["offset"] + 1
        if slice_limit is not None:
            focus = graph.slice(function, node, limit=slice_limit, effects=effects)
    elif (source.suffix.lower() not in (".ny", ".matrix", ".mat") or function is not None
          or node is not None or type(line) is not int or line <= 0):
        raise ValueError("Ny and Matrix require a positive source line")

    with tempfile.TemporaryDirectory(prefix="hive-probe-") as directory:
        artifact = Path(directory) / "probe.nil"
        command = [compiler, "--quiet", "--no-bundle", "--debug-info", "--emit-binary-nil"]
        for include in includes:
            command.extend(("-I", include))
        result = subprocess.run([*command, entry, "-o", artifact], capture_output=True,
                                timeout=timeout)
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout).decode("utf-8", "replace").strip())
        if graph is not None and source.read_bytes() != bytes(graph):
            raise RuntimeError("graph changed while compiling the debug program")
        stop = _stop(debugger, artifact, source, line, condition, args, timeout)

    bindings = stop["locals"]["vars"]
    if focus is not None:
        focus["values"] = {}
        params = graph.parameters(function)
        for key, op, *_ in focus["nodes"]:
            name = params[key - 1] if op == "param" else f"__hvb_{key}"
            # A loop may leave storage from a previous iteration. This
            # instruction has yet to execute in the current iteration.
            if key != node and name in bindings:
                value = bindings[name]
                size = len(json.dumps(value, separators=(",", ":")))
                if size <= 256:
                    focus["values"][str(key)] = value
                else:
                    focus.setdefault("omitted", {})[str(key)] = size
        return focus
    snapshot = {"source": str(source), "line": line, "fn": stop["fn"],
                "pc": stop["pc"], "stack": stop["stack"], "locals": bindings}
    if graph is not None:
        values = {name[6:]: value for name, value in bindings.items()
                  if re.fullmatch(r"__hvb_[0-9]+", name)}
        snapshot.update(function=function, node=node, offset=record["offset"],
                        opcode=record["name"], inputs=list(record["inputs"]), values=values)
    return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("entry")
    parser.add_argument("--source", help="imported source containing the breakpoint")
    parser.add_argument("--function")
    parser.add_argument("--node", type=int)
    parser.add_argument("--line", type=int)
    parser.add_argument("--condition", default="")
    parser.add_argument("--slice", type=int, dest="slice_limit", metavar="N",
                        help="return at most N upstream nodes and N edges with live values")
    parser.add_argument("--effects", action="store_true", help="include effect edges in --slice")
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("-I", dest="includes", action="append", default=[])
    parser.add_argument("--arg", dest="args", action="append", default=[])
    for name in ("compiler", "debugger", "assembler"):
        parser.add_argument("--" + name)
    try:
        snapshot = probe(**vars(parser.parse_args()))
    except (KeyError, ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 1
    print(json.dumps(snapshot, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
