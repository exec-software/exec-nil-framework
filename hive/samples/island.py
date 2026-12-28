"""Change Stillwater's shoreline through a single checked graph edit.

Run with hive.zip on PYTHONPATH and NIL_SDK set to the installed SDK.
Both input and output must be in the same folder. The output must be new.
"""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import Source, call


def island(ground, u, depth):
    # Reuse Stillwater's own distance function. Both the landscape and
    # reflection pass through this one return value.
    dx = call("contours::distance", u - 264)
    dz = call("contours::distance", depth - 12)
    peak = 7 - dx // 5 - dz // 2
    return (peak >= 0).select((ground > peak).select(ground, peak), ground)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("-I", dest="includes", action="append", default=[])
    args = parser.parse_args()
    src = Source(args.source, includes=[args.source.resolve().parent, *args.includes])
    if src.parameters("elevation") != ("u", "depth", "seed"):
        raise ValueError("expected Stillwater's elevation(u, depth, seed)")
    returns = [n["id"] for n in src.nodes("elevation") if n["name"] == "g_ret"]
    if len(returns) != 1:
        raise ValueError("expected a single elevation return")
    key, = returns
    result = src.splice("elevation", key, 0, island, 1, 2)
    result.save(args.output)
    print(f"elevation[{key}] now returns node {result.node('elevation', key)['inputs'][0]}")


if __name__ == "__main__":
    main()
