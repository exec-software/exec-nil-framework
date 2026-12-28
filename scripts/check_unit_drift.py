#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Check framework gitlinks against the inventory and the published units.

By default compare each repository's default branch tip. With --pinned,
verify the recorded commit is available instead. Framework revisions from
before the split compare their projected source files, with the original
kit and transform exemptions.
"""

import argparse
import json
import os
from pathlib import Path
import re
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


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo)


def tree(repo, rev):
    """A gitlink names one commit. Its files never appear in the parent tree."""
    links = {}
    blobs = {}
    for entry in git(repo, "ls-tree", "-rz", "--full-tree", rev).split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        mode, _, oid = meta.split()
        target = links if mode == b"160000" else blobs
        target[os.fsdecode(name)] = oid.decode("ascii")
    return links, blobs


def published(unit, pinned, need_files):
    name = unit["repository"]
    url = f"https://github.com/exec-software/{name}.git"
    ref = unit["commit"] if pinned else "HEAD"
    with tempfile.TemporaryDirectory() as repo:
        git(repo, "init", "--bare", "-q")
        try:
            git(repo, "fetch", "-q", "--no-tags", "--depth=1", url, ref)
        except subprocess.CalledProcessError:
            raise SystemExit(f"{name}: cannot fetch {ref}") from None
        commit = git(repo, "rev-parse", "--verify", "FETCH_HEAD^{commit}").decode().strip()
        return commit, tree(repo, commit)[1] if need_files else {}


def compare(args):
    units = json.loads((args.framework / args.manifest).read_text(encoding="utf-8"))
    if not isinstance(units, dict) or not units:
        raise ValueError("expected a nonempty unit inventory")
    if args.only is not None and args.only not in units:
        raise ValueError(f"unknown unit: {args.only!r}")
    links, files = tree(args.framework, args.rev)
    selected = [args.only] if args.only is not None else sorted(units)
    if links:
        if args.only is None and links.keys() != units.keys():
            raise ValueError("gitlinks and inventory disagree at: "
                             + ", ".join(sorted(links.keys() ^ units.keys())))
    else:
        spec = json.loads((args.framework / args.transforms).read_text(encoding="utf-8"))
        exempt = {
            f"{unit}/{entry['file']}"
            for unit, entries in spec["transforms"].items() for entry in entries
        }

    errors = []
    compared = 0
    for path in selected:
        unit = units[path]
        pin = unit["commit"]
        if not re.fullmatch(r"[0-9a-f]{40}", pin):
            raise ValueError(f"{path}: expected a full commit ID")
        if links and links.get(path) != pin:
            errors.append(f"{path}: gitlink {links.get(path, 'missing')} differs from pin {pin}")
            continue

        commit, held = published(unit, args.pinned, need_files=not links)
        if links or args.pinned:
            if commit != pin:
                source = "fetched commit" if args.pinned else "default branch"
                errors.append(f"{path}: {source} {commit} differs from pin {pin}")
        if links:
            compared += 1
            continue

        # Pre-split revisions contain actual files under the mount path.
        projected = 0
        for name, digest in files.items():
            if not name.startswith(path + "/"):
                continue
            rel = name[len(path) + 1:]
            if is_kit(rel) or name in exempt:
                continue
            projected += 1
            if rel not in held:
                errors.append(f"{name}: absent from the unit")
            elif held[rel] != digest:
                errors.append(f"{name}: differs from the unit")
        if not projected:
            errors.append(f"{path}: no projected files at {args.rev}")
        compared += projected

    label = "gitlinks" if links else "projected files"
    print(f"{label} compared: {compared} against "
          f"{'pinned commits' if args.pinned else 'default branches'}")
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--framework", type=Path, default=Path("."))
    ap.add_argument("--rev", default="HEAD")
    ap.add_argument("--manifest", default="nilf.units.json")
    ap.add_argument("--transforms", default="nilf.projection.json")
    ap.add_argument("--pinned", action="store_true",
                    help="compare the recorded commit instead of the unit's branch")
    ap.add_argument("--only", help="limit to one unit path")
    args = ap.parse_args()
    try:
        return compare(args)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
