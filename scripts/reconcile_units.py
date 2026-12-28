#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Reconcile historical copies in a pre-split framework checkout.

The units were published from a single import commit, and that commit carried
edits of its own, so neither side is a copy of the other. This classifies every
file against the import base and reports what reconciling would do. It writes
nothing unless --apply is given.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

KIT_EXACT = {
    "LICENSE", "SECURITY.md", "contributors.md", "readme.md", "README.md",
    "version", ".gitignore", "THIRD_PARTY.md", "notebook/README.md",
}


def is_kit(name):
    """A file the unit repository owns and the framework tree never holds."""
    return (name in KIT_EXACT or name.startswith(".github/")
            or name.startswith("djinn."))


def run(args, cwd, check=True):
    done = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if check and done.returncode:
        raise SystemExit(f"{' '.join(args)} in {cwd}: {done.stderr.strip()}")
    return done


def tree_blobs(repo, rev):
    out = run(["git", "ls-tree", "-r", rev], repo).stdout
    blobs = {}
    for line in out.split("\n"):
        if not line.strip():
            continue
        meta, name = line.split("\t", 1)
        if meta.startswith("160000 "):
            raise SystemExit(f"{repo} at {rev} contains gitlinks. Reconcile only pre-split trees.")
        blobs[name] = meta.split()[2]
    return blobs


def blob_text(repo, digest):
    return run(["git", "cat-file", "blob", digest], repo).stdout


def classify(base, head, comp):
    """base, head and comp are blob digests or None."""
    if comp == head:
        return "current"
    if comp is None:
        return "absent_in_unit" if head else "gone_both"
    if head is None:
        return "new_in_unit" if base is None else "removed_from_framework"
    if base is None:
        return "added_both"
    if comp == base:
        return "framework_newer"
    if head == base:
        return "unit_only"
    return "both_changed"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--framework", required=True)
    ap.add_argument("--units", required=True, help="directory of cloned unit repositories")
    ap.add_argument("--manifest", required=True, help="nilf.units.json")
    ap.add_argument("--base", required=True, help="the import commit the units were published from")
    ap.add_argument("--head", default="master")
    ap.add_argument("--apply", action="store_true", help="write the reconciled files into the framework tree")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if args.apply:
        # Even an explicit historical --head writes into the current checkout.
        index = run(["git", "ls-files", "--stage"], args.framework).stdout
        if any(line.startswith("160000 ") for line in index.splitlines()):
            raise SystemExit("Refusing to reconcile into a checkout with gitlinks.")
        tree_blobs(args.framework, "HEAD")
    units = json.load(open(args.manifest, encoding="utf-8"))
    base = tree_blobs(args.framework, args.base)
    head = tree_blobs(args.framework, args.head)

    buckets = {}
    merged = []
    conflicted = []
    for upath, spec in sorted(units.items()):
        repo = os.path.join(args.units, spec["repository"])
        if not os.path.isdir(repo):
            raise SystemExit(f"missing unit clone: {repo}")
        comp = tree_blobs(repo, "HEAD")
        for name, digest in sorted(comp.items()):
            if is_kit(name):
                continue
            # A unit holds its own directory's files plus copies the framework
            # keeps at the root, so resolve the framework path for each.
            owned = f"{upath}/{name}"
            key = owned if (owned in head or owned in base) else name
            verdict = classify(base.get(key), head.get(key), digest)
            buckets.setdefault(verdict, []).append((upath, name, key))
            if verdict != "both_changed":
                continue
            # Three sides differ: merge them rather than choose.
            with tempfile.TemporaryDirectory() as work:
                paths = {}
                for tag, which in (("base", base[key]), ("ours", head[key]), ("theirs", digest)):
                    paths[tag] = os.path.join(work, tag)
                    src = repo if tag == "theirs" else args.framework
                    open(paths[tag], "w", encoding="utf-8").write(blob_text(src, which))
                done = run(["git", "merge-file", "-L", "framework", "-L", "import base",
                            "-L", spec["repository"], paths["ours"], paths["base"],
                            paths["theirs"]], args.framework, check=False)
                text = open(paths["ours"], encoding="utf-8").read()
                if done.returncode == 0:
                    merged.append((upath, name, key, text))
                else:
                    conflicted.append((upath, name, key, max(done.returncode, 0)))

    order = ["current", "framework_newer", "unit_only", "both_changed", "new_in_unit",
             "added_both", "removed_from_framework", "absent_in_unit", "gone_both"]
    print(f"{'verdict':24s} {'files':>6s}  meaning")
    meaning = {
        "current": "identical; nothing to do",
        "framework_newer": "unit holds the import-time copy; framework moved",
        "unit_only": "changed in the unit alone; the framework lacks it",
        "both_changed": "all three differ; merged below",
        "new_in_unit": "added in the unit; never in the framework",
        "added_both": "added on both sides independently",
        "removed_from_framework": "the framework deleted it after the split",
        "absent_in_unit": "the framework added it after the split",
        "gone_both": "absent either side",
    }
    for verdict in order:
        rows = buckets.get(verdict, [])
        if rows:
            print(f"{verdict:24s} {len(rows):6d}  {meaning[verdict]}")
    print()
    print(f"three-way merges clean      {len(merged):6d}")
    print(f"three-way merges conflicted {len(conflicted):6d}")
    if conflicted:
        print("\nconflicted, needing a decision:")
        for upath, name, key, hunks in conflicted:
            print(f"    {hunks:3d} hunk(s)  {key}   (unit {upath})")
    if args.verbose:
        for verdict in ("unit_only", "new_in_unit", "added_both", "removed_from_framework"):
            rows = buckets.get(verdict, [])
            if not rows:
                continue
            print(f"\n{verdict}:")
            for upath, name, key in rows:
                print(f"    {key}   (unit {upath})")

    if not args.apply:
        print("\nreport only; nothing written. Pass --apply to write the reconciled files.")
        return 0

    if conflicted:
        print("\nrefusing to write while a merge is conflicted: settle those first.")
        return 1
    written = 0
    for upath, name, key, text in merged:
        dst = os.path.join(args.framework, key)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, "w", encoding="utf-8").write(text)
        written += 1
    for verdict in ("unit_only", "new_in_unit"):
        for upath, name, key in buckets.get(verdict, []):
            repo = os.path.join(args.units, units[upath]["repository"])
            dst = os.path.join(args.framework, key)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(os.path.join(repo, name), dst)
            written += 1
    print(f"\nwrote {written} file(s) into {args.framework}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
