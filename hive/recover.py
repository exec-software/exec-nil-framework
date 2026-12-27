"""Inspect a Hivemind source journal or export a revision without starting the VM."""

import argparse
import json
from pathlib import Path
import sys

from . import LiveJournal


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, json.dumps({"error": message}) + "\n")


def inspect(journal, snapshot=None, *, compare=None):
    history = journal.history
    if not history:
        raise ValueError("journal contains no accepted revisions")
    if snapshot is None:
        snapshot = history[-1]
    files = journal.files(snapshot)
    index = history.index(snapshot)
    previous = history[index - 1] if index else None
    if compare is not None:
        previous = compare
    before = journal.files(previous) if previous is not None else {}
    changes = []
    for path in sorted(before.keys() | files.keys()):
        old, new = before.get(path), files.get(path)
        if old != new:
            changes.append({"path": path, "before": None if old is None else len(old),
                            "after": None if new is None else len(new)})
    return {"entry": journal.entry, "history": history, "snapshot": snapshot,
            "previous": previous, "changes": changes}


def main():
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("journal", type=Path)
    parser.add_argument("--snapshot", type=int, metavar="ID", help="retained revision (default latest)")
    parser.add_argument("--compare", type=int, metavar="ID", help="override the earlier revision")
    parser.add_argument("--graph", metavar="PATH", help="compare one .hvb by node ID using nilassembler")
    parser.add_argument("--limit", type=int, help="cap graph change records (default 32)")
    parser.add_argument("--freeze", type=Path, metavar="NEW_DIRECTORY",
                        help="export all selected project files into a new directory")
    args = parser.parse_args()
    if args.limit is not None and not args.graph:
        parser.error("--limit requires --graph")
    try:
        journal = LiveJournal(args.journal)
        result = inspect(journal, args.snapshot, compare=args.compare)
        if args.graph is not None:
            if result["previous"] is None:
                raise ValueError("select a second retained revision with --compare")
            result["graph"] = {"path": args.graph, **journal.diff(
                args.graph, result["previous"], result["snapshot"],
                limit=32 if args.limit is None else args.limit)}
        if args.freeze is not None:
            result["frozen"] = str(journal.freeze(args.freeze, snapshot=result["snapshot"]))
    except (KeyError, OSError, RuntimeError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
