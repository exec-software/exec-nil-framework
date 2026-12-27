#!/usr/bin/env python3
"""Profile, edit and freeze the bundled Stillwater scene in a single live VM."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from subprocess import DEVNULL

from hive import LiveBuffer, branch, break_if, cell, loop
from hive.profile import compare, save


# These IDs belong to the scene distributed with Revision 1. Avoid splicing
# a different computation if a checkout has since regenerated its graph.
SOURCE = "c2debb22e5390fb3ae401464e44e43996b86e4d266d05e7bb522e05f28058465"
FRAME = "0d16f8e90345f49279bdafd8a728a6f555a0128f5bf9b3fd6342db87aeb8e88e"


def blocks(left, right, row, pixels, color):
    """Write complete eight-pixel groups, leaving the tail to the original loop."""
    cursor = cell(left)

    def wide():
        last = right - 8

        @loop
        def write():
            x = cursor.v
            break_if(x > last)
            start = row + x
            pixels[start] = color
            for offset in range(1, 8):
                pixels[start + offset] = color
            cursor.v = x + 8

    branch(left < right, wide)
    return cursor.v


def run(scene, output):
    files = {p.name: p.read_bytes() for p in scene.iterdir()
             if p.is_file() and p.suffix in (".hvb", ".ny", ".matrix")}
    if sha256(files["main.hvb"]).hexdigest() != SOURCE:
        raise ValueError("expected the Stillwater scene bundled with Hivemind Revision 1")
    output.mkdir(mode=0o700)
    image = output / "scene.tga"
    with LiveBuffer("main.hvb", files, profile=True, source="trail.hvb", probe=("centerline", 6),
                    args=["--live", str(image), "37", "0", "1"], stdout=DEVNULL) as live:
        vm = live.vm

        def checked(frame):
            profile = vm.profile
            if any(frame[key] != profile[key] for key in ("pid", "generation", "run")):
                raise RuntimeError("profile belongs to a different frame")
            if profile["totals"]["errors"] or vm.probe["nodes"][0] != [6, "int", 164]:
                raise RuntimeError("unexpected fault or trail position")
            if sha256(image.read_bytes()).hexdigest() != FRAME:
                raise RuntimeError("render differs from the reference frame")
            return profile

        # The first frame allocates persistent buffers. Compare two warm frames.
        checked(live.wait(timeout=240))
        image.unlink()
        before = checked(vm.rerun(timeout=240))
        save(output / "before.json", before)
        image.unlink()
        # Box node 137 holds the starting column. Its first input provides
        # left. Right, row, pixel buffer and color are existing graph IDs.
        candidate = live.source("main.hvb").splice("box", 137, 0, blocks, 16, 136, 1, 6)
        after = checked(live.push("main.hvb", candidate, timeout=240))
        save(output / "after.json", after)
        change = compare(before, after, limit=5)
        if before["pid"] != after["pid"] or after["generation"] != before["generation"] + 1:
            raise RuntimeError("expected a hot edit in the same VM")
        if change["delta"] >= 0 or after["totals"]["allocated_bytes"] > before["totals"]["allocated_bytes"]:
            raise RuntimeError("edit failed the instruction or allocation budget")
        live.freeze(output / "optimized")
        print(json.dumps({"frame_sha256": FRAME, "pid": vm.pid, "instructions": change},
                         separators=(",", ":")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path, help="trusted Stillwater/code/terrain directory")
    parser.add_argument("output", type=Path, help="new directory for reports, image and frozen source")
    args = parser.parse_args()
    run(args.scene.resolve(strict=True), args.output.resolve())
