#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Fail if a source unit's own directory has drifted from the framework tree.

A unit's directory is projected from this tree. Its kit files, its root-level
guide and notebook excerpts and the transforms named in nilf.projection.json
are the unit's own and are not compared. Anything else differing means work
was done in one place and not the other, which is the failure this check
exists to catch early rather than at the next pin.

With --pinned it compares the commit nilf.units.json records. Without it, the
unit's current branch, so drift is caught as soon as it appears.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile

KIT_EXACT = {
    "LICENSE", "SECURITY.md", "contributors.md", "readme.md", "README.md",
    "version", ".gitignore", "THIRD_PARTY.md",
}


def is_kit(name):
    return (name in KIT_EXACT or name.startswith(".github/")
            or name.startswith("djinn.") or name == "notebook/README.md")


def blobs(repo, rev, prefix=None):
    args = ["git", "ls-tree", "-r", rev] + ([f"{prefix}/"] if prefix else [])
    done = subprocess.run(args, cwd=repo, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"{' '.join(args)}: {done.stderr.strip()}")
    out = {}
    for line in done.stdout.split("\n"):
        if line.strip():
            meta, name = line.split("\t", 1)
            out[name] = meta.split()[2]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--framework", default=".")
    ap.add_argument("--rev", default="HEAD")
    ap.add_argument("--manifest", default="nilf.units.json")
    ap.add_argument("--transforms", default="nilf.projection.json")
    ap.add_argument("--pinned", action="store_true",
                    help="compare the recorded commit instead of the unit's branch")
    ap.add_argument("--only", help="limit to one unit path")
    args = ap.parse_args()

    units = json.load(open(os.path.join(args.framework, args.manifest), encoding="utf-8"))
    spec = json.load(open(os.path.join(args.framework, args.transforms), encoding="utf-8"))
    # A transformed file is correct in both layouts and differs between them.
    exempt = {
        f"{unit}/{entry['file']}"
        for unit, entries in spec["transforms"].items() for entry in entries
    }

    tree = blobs(args.framework, args.rev)
    drifted = []
    missing = []
    for upath, unit in sorted(units.items()):
        if args.only and upath != args.only:
            continue
        url = f"https://github.com/exec-software/{unit['repository']}.git"
        with tempfile.TemporaryDirectory() as work:
            clone = os.path.join(work, unit["repository"])
            if args.pinned:
                subprocess.run(["git", "init", "-q", clone], check=True)
                fetch = subprocess.run(["git", "fetch", "-q", "--depth", "1", url, unit["commit"]],
                                       cwd=clone, capture_output=True, text=True)
                if fetch.returncode:
                    raise SystemExit(f"{unit['repository']}: cannot fetch {unit['commit'][:12]}")
                rev = "FETCH_HEAD"
            else:
                done = subprocess.run(["git", "clone", "-q", "--depth", "1", url, clone],
                                      capture_output=True, text=True)
                if done.returncode:
                    raise SystemExit(f"{unit['repository']}: cannot clone: {done.stderr.strip()}")
                rev = "HEAD"
            held = blobs(clone, rev)

        for path, digest in tree.items():
            if not path.startswith(f"{upath}/"):
                continue
            rel = path[len(upath) + 1:]
            if is_kit(rel) or path in exempt:
                continue
            if rel not in held:
                missing.append(path)
            elif held[rel] != digest:
                drifted.append(path)

    width = max((len(u) for u in units), default=4)
    print(f"units checked: {len(units) if not args.only else 1}"
          f"   comparing: {'pinned commit' if args.pinned else 'unit branch'}")
    print(f"  absent from the unit : {len(missing)}")
    print(f"  differing            : {len(drifted)}")
    for path in missing:
        print(f"    absent    {path}")
    for path in drifted:
        print(f"    differs   {path}")
    if missing or drifted:
        print("\nA unit's own directory is projected from this tree. Reconcile with")
        print("scripts/reconcile_units.py, then rebuild the unit with")
        print("scripts/project_units.py; do not edit a projected file in the unit.")
        return 1
    print("\nno drift: every projected file matches this tree.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
