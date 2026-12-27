#!/usr/bin/env python3
"""Compare timed and counts-only profiling on warm Stillwater frames."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from statistics import median
from subprocess import DEVNULL
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from hive import LiveBuffer


FRAME = "0d16f8e90345f49279bdafd8a728a6f555a0128f5bf9b3fd6342db87aeb8e88e"
MODES = {"timed": True, "counts": "counts"}


def cpu_ns(pid):
    """VM user + system CPU time. Linux reports these in whole clock ticks."""
    if sys.platform.startswith("linux"):
        try:
            # The command in field 2 can contain spaces and closing parentheses.
            fields = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b")", 1)[1].split()
            ticks = int(fields[11]) + int(fields[12])
            return ticks * 1_000_000_000 // os.sysconf("SC_CLK_TCK")
        except (OSError, IndexError, ValueError):
            pass
    return None


def checked(vm, frame, image, mode):
    profile, probe = vm.profile, vm.probe
    if any(item[key] != frame[key] for item in (profile, probe)
           for key in ("pid", "generation", "run")):
        raise RuntimeError("stale probe or profile")
    if profile["truncated"] or profile["unresolved_graphs"] or profile["totals"]["errors"]:
        raise RuntimeError("incomplete profile or guest fault")
    if probe["function"] != "centerline" or probe["nodes"][0] != [6, "int", 164]:
        raise RuntimeError("unexpected trail position")
    if sha256(image.read_bytes()).hexdigest() != FRAME:
        raise RuntimeError("render differs from the reference frame")
    image.unlink()  # The next run must create its own frame.

    timed = mode == "timed"
    rows = profile["sites"]
    if (profile.get("timing", True) != timed or ("ns" in profile["totals"]) != timed
            or any(("ns" in row) != timed for row in rows)):
        raise RuntimeError("unexpected timing mode")

    def counters(item):
        return {k: v for k, v in item.items() if k != "ns"}

    sites = sorted(map(counters, rows), key=lambda r: (r["file"], r["line"]))
    focus = {k: v for k, v in probe.items() if k not in ("pid", "generation", "run")}
    focus["source"] = Path(focus["source"]).name
    return counters(profile["totals"]), sites, focus


def run(scene, repetitions, timeout):
    files = {p.name: p.read_bytes() for p in scene.iterdir()
             if p.is_file() and p.suffix in (".hvb", ".ny", ".matrix")}
    samples, sessions = [], {}
    with TemporaryDirectory(prefix="stillwater-bench-") as tmp, ExitStack() as stack:
        image = Path(tmp).resolve() / "scene.tga"
        for mode, setting in MODES.items():
            live = stack.enter_context(LiveBuffer(
                "main.hvb", files, profile=setting, source="trail.hvb", probe=("centerline", 6),
                args=["--live", str(image), "37", "0", "1"], stdout=DEVNULL))
            sessions[mode] = live.vm
            cold = checked(live.vm, live.wait(timeout=timeout), image, mode)
            if mode == "timed":
                warmup = cold
            elif cold != warmup:
                raise RuntimeError("warm-up counters, sites or probe differ")

        for pair in range(repetitions):
            order = list(MODES)
            if pair % 2:
                order.reverse()
            for mode in order:
                vm = sessions[mode]
                cpu_start = cpu_ns(vm.pid)
                start = perf_counter_ns()
                frame = vm.rerun(timeout=timeout)
                wall = perf_counter_ns() - start
                cpu_end = cpu_ns(vm.pid)
                cpu = None if cpu_start is None or cpu_end is None else cpu_end - cpu_start
                current = checked(vm, frame, image, mode)
                if mode == order[0]:
                    reference = current
                elif current != reference:
                    raise RuntimeError(f"frame pair {pair + 1} differs in counters, sites or probe")
                samples.append(dict(pair=pair + 1, mode=mode, wall_ns=wall, vm_cpu_ns=cpu))

    medians = {}
    for mode in MODES:
        rows = [s for s in samples if s["mode"] == mode]
        medians[mode] = {k: median(r[k] for r in rows) if all(r[k] is not None for r in rows) else None
                         for k in ("wall_ns", "vm_cpu_ns")}
    return dict(frame_sha256=FRAME, verified_pairs=repetitions, site_count=len(reference[1]),
                last_frame_counters=reference[0], medians=medians, samples=samples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path, help="trusted Stillwater/code/terrain directory")
    parser.add_argument("--repetitions", type=int, default=2,
                        help="number of paired warm reruns (default 2, alternating order)")
    parser.add_argument("--timeout", type=float, default=300, help="seconds per frame (default 300)")
    args = parser.parse_args()
    if args.repetitions < 1 or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("repetitions and timeout must be positive and finite")
    print(json.dumps(run(args.scene.resolve(strict=True), args.repetitions, args.timeout),
                     separators=(",", ":")))
