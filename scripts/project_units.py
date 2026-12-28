#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Reconstruct source units from a pre-split framework revision.

Use an empty output location. Current framework revisions contain gitlinks
and the components own their own sources.

The original split used framework sources plus unit-specific guides and
notebooks, kit files and a few path transforms. This tool preserves that
historical process for comparing older revisions.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys

KIT_EXACT = {
    "LICENSE", "SECURITY.md", "contributors.md", "readme.md", "README.md",
    "version", ".gitignore", "THIRD_PARTY.md",
}


def is_kit(name):
    return (name in KIT_EXACT or name.startswith(".github/")
            or name.startswith("djinn.") or name == "notebook/README.md")


def framework_files(repo, rev, prefix):
    out = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", rev, "--", f"{prefix}/"],
                         cwd=repo, capture_output=True, text=True, check=True).stdout
    names = [n for n in out.split("\0") if n]
    if not names or any(not name.startswith(prefix + "/") for name in names):
        raise SystemExit(f"{prefix}: projection requires a source directory at a pre-split revision")
    return names


def apply_transforms(root, entries):
    for spec in entries:
        target = os.path.join(root, spec["file"])
        if not os.path.exists(target):
            raise SystemExit(f"transform target missing: {spec['file']}")
        text = open(target, encoding="utf-8").read()
        for swap in spec.get("replace", []):
            if swap["from"] not in text:
                raise SystemExit(f"transform text absent in {spec['file']}: {swap['from'][:60]}")
            text = text.replace(swap["from"], swap["to"])
        added = spec.get("append_lines")
        if added:
            have = text.split("\n")
            text = text.rstrip("\n") + "\n" + "\n".join(a for a in added if a not in have) + "\n"
        open(target, "w", encoding="utf-8").write(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--framework", required=True)
    ap.add_argument("--rev", default="master")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--transforms", required=True)
    ap.add_argument("--published", required=True, help="clones of the units as published")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", help="limit to one unit path")
    args = ap.parse_args()

    units = json.load(open(args.manifest, encoding="utf-8"))
    transforms = json.load(open(args.transforms, encoding="utf-8"))["transforms"]
    if args.only and args.only not in units:
        ap.error(f"unknown unit: {args.only}")
    # A gitlink is returned as the bare mount name, with no child files.
    # Check all mounts before creating any output or touching prior work.
    files = {path: framework_files(args.framework, args.rev, path)
             for path in units if not args.only or args.only == path}

    summary = []
    for upath, spec in sorted(units.items()):
        if args.only and upath != args.only:
            continue
        repo = spec["repository"]
        dest = os.path.join(args.out, repo)
        if os.path.lexists(dest):
            raise SystemExit(f"Refusing to replace an existing unit directory: {dest}")
        os.makedirs(dest)

        # The unit's own directory, straight from the framework tree.
        projected = 0
        for name in files[upath]:
            rel = name[len(upath) + 1:]
            target = os.path.join(dest, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            blob = subprocess.run(["git", "show", f"{args.rev}:{name}"],
                                  cwd=args.framework, capture_output=True, check=True).stdout
            open(target, "wb").write(blob)
            projected += 1

        # Everything the published unit owns that the framework does not supply.
        kept = 0
        prior = os.path.join(args.published, repo)
        if os.path.isdir(prior):
            listed = subprocess.run(["git", "ls-files", "-z"], cwd=prior,
                                    capture_output=True, text=True, check=True).stdout
            for name in (n for n in listed.split("\0") if n):
                target = os.path.join(dest, name)
                # The unit owns its kit files, so those override the
                # projection even where the framework holds the same name
                # inside the unit directory. Everything else the framework
                # does not supply is the unit's hand-written excerpt. The
                # pre-split framework supplied the source in this layout.
                if os.path.exists(target) and not is_kit(name):
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copyfile(os.path.join(prior, name), target)
                kept += 1

        apply_transforms(dest, transforms.get(upath, []))
        summary.append((upath, repo, projected, kept, os.path.isdir(prior)))

    print(f"{'unit':26s} {'projected':>9s} {'kept':>6s}  published")
    for upath, repo, projected, kept, had in summary:
        print(f"{upath:26s} {projected:9d} {kept:6d}  {'yes' if had else 'NEW'}")
    print(f"\nwrote {len(summary)} unit tree(s) under {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
