"""Query or edit one graph record, with machine-readable output."""

import argparse
import json
from pathlib import Path
import sys

from . import GRAPH_VERSION, REVISION
from .editor import Binary, Call, Rejected, Source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=json.dumps({
        "language": "Hivemind", "revision": REVISION, "graph_version": GRAPH_VERSION,
        "extension": ".hvb"}, separators=(",", ":")))
    parser.add_argument("path", type=Path)
    parser.add_argument("function", nargs="?")
    parser.add_argument("id", nargs="?", type=int)
    parser.add_argument("-I", dest="includes", action="append", default=[])
    position = parser.add_mutually_exclusive_group()
    position.add_argument("--offset", type=int, help="zero-based diagnostic byte offset")
    position.add_argument("--line", type=int, help="one-based NIL runtime or debugger location")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--diff", type=Path, metavar="OTHER", help="compare two graphs by function and node ID")
    actions.add_argument("--int", type=int)
    actions.add_argument("--raw", type=Path, help="read literal bytes directly from a file")
    actions.add_argument("--call", help="redirect an existing call, retaining arguments")
    actions.add_argument("--binary", nargs=3, metavar=("OP", "LEFT_ID", "RIGHT_ID"))
    actions.add_argument("--rewire", nargs=2, type=int, metavar=("SLOT", "TARGET_ID"),
                         help="redirect one zero-based data input")
    actions.add_argument("--slice", choices=("up", "down"),
                         help="trace dependencies (up) or consumers (down)")
    parser.add_argument("--effects", action="store_true", help="include effect edges in the slice")
    parser.add_argument("--limit", type=int,
                        help="cap listed functions or nodes, change records, or slice nodes and edges")
    parser.add_argument("--skip", type=int, help="skip this many rows in a module or function listing")
    publish = parser.add_mutually_exclusive_group()
    publish.add_argument("-o", type=Path, help="write a new sibling .hvb file")
    publish.add_argument("--apply", action="store_true", help="publish the checked edit in place")
    args = parser.parse_args()
    editing = any(x is not None for x in (args.int, args.raw, args.call, args.binary, args.rewire))
    locating = args.offset is not None or args.line is not None
    if locating and (editing or args.function is not None):
        parser.error("a byte location takes the place of a function and ID for queries")
    if editing and args.id is None:
        parser.error("an edit needs a function and node ID")
    if args.slice and args.id is None and not locating:
        parser.error("a slice needs a function and node ID")
    if args.diff is not None and (locating or args.function is not None):
        parser.error("--diff compares entire source files")
    if args.effects and not args.slice:
        parser.error("--effects requires --slice")
    listing = not locating and args.id is None and args.diff is None and not args.slice
    if args.skip is not None and not listing:
        parser.error("--skip requires a module or function listing")
    if args.limit is not None and not (listing or args.slice or args.diff is not None):
        parser.error("--limit requires a listing, --slice or --diff")
    if (args.apply or args.o is not None) and not editing:
        parser.error("publication requires an edit")
    try:
        source = Source(args.path, includes=args.includes)
        if locating:
            location = source.locate(args.offset if args.offset is not None else args.line - 1)
            if location is None:
                raise ValueError("location is outside graph instructions")
            args.function, args.id = location["function"], location["node"]
        if args.diff is not None:
            result = source.diff(Source(args.diff), limit=32 if args.limit is None else args.limit)
        elif args.function is None and args.limit is None and args.skip is None:
            result = {"functions": source.functions()}
        elif listing:
            result = source.listing(args.function, limit=args.limit, skip=args.skip or 0)
        elif args.slice:
            result = source.slice(args.function, args.id, args.slice, effects=args.effects,
                                  limit=32 if args.limit is None else args.limit)
        else:
            if args.rewire:
                source = source.rewire(args.function, args.id, *args.rewire)
            elif editing:
                if args.raw is not None:
                    replacement = args.raw.read_bytes()
                elif args.call is not None:
                    replacement = Call(args.call)
                elif args.binary:
                    op, left, right = args.binary
                    replacement = Binary(op, int(left), int(right))
                else:
                    replacement = args.int
                source = source.edit(args.function, {args.id: replacement})
            result = source.node(args.function, args.id)
            if locating:
                result["function"] = args.function
            if editing:
                result["saved"] = str(source.save(args.o)) if args.apply or args.o else None
        print(json.dumps(result, separators=(",", ":")))
        return 0
    except Rejected as error:
        print(json.dumps({"diagnostics": error.diagnostics}, separators=(",", ":")), file=sys.stderr)
    except (OSError, RuntimeError, KeyError, ValueError, TypeError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
