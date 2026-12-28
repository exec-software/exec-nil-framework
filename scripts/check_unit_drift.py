#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Check published source pins without changing the framework checkout.

Check the inventory and Git links of the requested revision, then fetch each
exact commit into disposable storage. --tracking also reports components
whose main branch differs. For a pre-split --rev, compare projected blobs
and apply the historical transform rules instead.
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nilf_units import url as unit_url, validate_pins, verify_unit


KIT_EXACT = {
    "LICENSE", "SECURITY.md", "contributors.md", "readme.md", "README.md",
    "version", ".gitignore", "THIRD_PARTY.md",
}


def is_kit(name):
    return (name in KIT_EXACT or name.startswith(".github/")
            or name.startswith("djinn.") or name == "notebook/README.md")


def tree_entries(repo, rev):
    args = ["git", "ls-tree", "-r", "-z", rev]
    done = subprocess.run(args, cwd=repo, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"{' '.join(args)}: {done.stderr.strip()}")
    out, links = {}, {}
    for line in done.stdout.split("\0"):
        if line.strip():
            meta, name = line.split("\t", 1)
            mode, _, oid = meta.split()
            if mode == "160000":
                links[name] = oid
            else:
                # A script can keep its exact blob and still stop working.
                out[name] = (mode, oid)
    return out, links


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, encoding="utf-8")


def check_pins(root, rev, links, only, tracking):
    # Inspect a single committed tree, even when the working copy is dirty or
    # another revision is currently staged. Validate all routes before fetching.
    units = validate_pins(
        git(root, "show", rev + ":nilf.units.json"),
        git(root, "show", rev + ":.gitmodules"),
        links,
        git(root, "show", rev + ":djinn.nilf.nildata"),
    )
    if only is not None and only not in units:
        raise ValueError(f"Unknown unit: {only}")
    differences = []
    for mount, unit in sorted(units.items()):
        if only and mount != only:
            continue
        name = unit["repository"]
        pin = unit["commit"]
        url = unit_url(name)
        with tempfile.TemporaryDirectory() as folder:
            checkout = Path(folder).resolve()
            git(checkout, "init", "-q")
            git(checkout, "fetch", "-q", "--no-recurse-submodules", "--no-tags",
                "--depth=1", url, pin)
            git(checkout, "checkout", "-q", "--no-recurse-submodules", "--detach", "FETCH_HEAD")
            verify_unit(checkout, unit)
            if tracking:
                tip = git(checkout, "ls-remote", "--exit-code", url, "refs/heads/main").split()[0]
                if tip != pin:
                    differences.append((mount, pin, tip))

    count = 1 if only else len(units)
    print(f"Framework {rev[:12]} verified {count} published pin{'s' if count != 1 else ''}.")
    for mount, pin, tip in differences:
        print(f"{mount}: pinned {pin[:12]}, main {tip[:12]}")
    if differences:
        print("Review component releases before updating the framework inventory and gitlinks.")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--framework", default=".")
    ap.add_argument("--rev", default="HEAD")
    ap.add_argument("--manifest", default="nilf.units.json")
    ap.add_argument("--transforms", default="nilf.projection.json")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--pinned", action="store_true", help="check published pins only")
    mode.add_argument("--tracking", action="store_true", help="also compare pins with unit main branches")
    ap.add_argument("--only", help="limit to one unit path")
    args = ap.parse_args()

    rev = git(args.framework, "rev-parse", "--verify", "--end-of-options", args.rev + "^{commit}").strip()
    tree, links = tree_entries(args.framework, rev)
    if links or "nilf.units.json" in tree:
        if args.manifest != "nilf.units.json":
            ap.error("use the committed nilf.units.json when checking source pins")
        return check_pins(args.framework, rev, links, args.only, not args.pinned)

    # Historical monolithic revisions have no committed unit inventory.
    with open(os.path.join(args.framework, args.manifest), encoding="utf-8") as source:
        units = json.load(source)
    if not isinstance(units, dict) or not units:
        ap.error("empty or invalid historical unit inventory")
    if args.only is not None and args.only not in units:
        ap.error(f"unknown unit: {args.only}")
    with open(os.path.join(args.framework, args.transforms), encoding="utf-8") as source:
        spec = json.load(source)
    # A transformed file is correct in both layouts and differs between them.
    exempt = {
        f"{unit}/{entry['file']}"
        for unit, entries in spec["transforms"].items() for entry in entries
    }

    compared = 0
    drifted = []
    missing = []
    for upath, unit in sorted(units.items()):
        if args.only and upath != args.only:
            continue
        projected = {path: digest for path, digest in tree.items()
                     if path.startswith(f"{upath}/") and path not in exempt
                     and not is_kit(path[len(upath) + 1:])}
        if not projected:
            raise ValueError(f"{upath}: no projected files to compare")
        compared += len(projected)
        url = unit_url(unit["repository"])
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
            held, _ = tree_entries(clone, rev)

        for path, entry in projected.items():
            rel = path[len(upath) + 1:]
            if rel not in held:
                missing.append(path)
            elif held[rel] != entry:
                detail = f" (mode {entry[0]} -> {held[rel][0]})" if entry[0] != held[rel][0] else ""
                drifted.append(path + detail)

    print(f"units checked: {len(units) if not args.only else 1}"
          f"   comparing: {'pinned commit' if args.pinned else 'unit branch'}")
    print(f"  projected files      : {compared}")
    print(f"  absent from the unit : {len(missing)}")
    print(f"  differing            : {len(drifted)}")
    for path in missing:
        print(f"    absent    {path}")
    for path in drifted:
        print(f"    differs   {path}")
    if missing or drifted:
        print("\nReview these differences against the historical framework revision.")
        return 1
    print("\nno drift: every projected file matches this tree.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Unit drift check failed: {exc}")
