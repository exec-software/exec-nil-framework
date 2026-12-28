#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Check the framework's source units without changing the checkout.

The split tree pins each unit with a Git link. Compare these links to the
inventory, Git configuration and Djinn inputs before looking up any remote.
For revisions before the split, retain the projected-file comparison.
"""

import argparse
import json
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
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True,
                            text=True, encoding="utf-8")
    if result.returncode:
        raise ValueError(f"git {args[0]}: {result.stderr.strip()}")
    return result.stdout


def tree(repo, rev):
    blobs, links = {}, {}
    for record in git(repo, "ls-tree", "-rz", rev).split("\0"):
        if record:
            meta, path = record.split("\t", 1)
            mode, _, digest = meta.split()
            (links if mode == "160000" else blobs)[path] = digest
    return blobs, links


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate entry: {key}")
        result[key] = value
    return result


def inventory(raw):
    units = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(units, dict) or not units:
        raise ValueError("empty or invalid unit inventory")
    repos = set()
    for path, unit in units.items():
        if not re.fullmatch(r"[a-z][a-z0-9_-]*(/[a-z][a-z0-9_-]*)*", path):
            raise ValueError(f"invalid unit path: {path}")
        if not isinstance(unit, dict) or not all(
                isinstance(unit.get(k), str) and unit[k] for k in ("repository", "commit", "version")):
            raise ValueError(f"{path}: expected repository, commit and version")
        repo = unit["repository"]
        if not re.fullmatch(r"exec-nilf-[a-z0-9]+(-[a-z0-9]+)*", repo) or repo in repos:
            raise ValueError(f"{path}: invalid or duplicate NIL repository: {repo}")
        repos.add(repo)
        if not re.fullmatch(r"[0-9a-f]{40}", unit["commit"]):
            raise ValueError(f"{path}: expected a full commit ID")
    return units


def unit_url(unit):
    # Never follow a URL supplied by a proposed .gitmodules change.
    return f"https://github.com/exec-software/{unit['repository']}.git"


def same_paths(label, held, expected):
    missing = sorted(set(expected) - set(held))
    extra = sorted(set(held) - set(expected))
    if missing or extra:
        raise ValueError(f"{label}: missing {missing}, unexpected {extra}")


def djinn_paths(document):
    # The bootstrap must work before a NILData reader has been compiled.
    # Recognize only the simple build.units string list used by this project.
    lines = [s.strip() for s in document.splitlines() if s.strip()]
    if lines.count("units is an array") != 1 or lines.count("build is an object") != 1:
        raise ValueError("expected one Djinn build.units array")
    start = lines.index("units is an array")
    build = lines.index("build is an object")
    if start <= build or "end object" in lines[build:start]:
        raise ValueError("Djinn units must belong to build")
    paths = set()
    for line in lines[start + 1:]:
        if line == "end array":
            return paths
        item = re.fullmatch(r'item is "([^"]+)"', line)
        if not item or item[1] in paths:
            raise ValueError(f"invalid or duplicate Djinn unit: {line}")
        paths.add(item[1])
    raise ValueError("unterminated Djinn build.units array")


def check_layout(root, rev, units, links):
    same_paths("gitlinks", links, units)
    project = git(root, "show", f"{rev}:djinn.nilf.nildata")
    same_paths("Djinn build.units", djinn_paths(project), units)
    config = git(root, "config", "--no-includes", "--null", "--blob",
                 f"{rev}:.gitmodules", "--list")
    actual = unique(entry.split("\n", 1) for entry in config.split("\0") if entry)
    expected = {}
    for path, unit in units.items():
        if links[path] != unit["commit"]:
            raise ValueError(f"{path}: gitlink {links[path]} differs from inventory {unit['commit']}")
        key = "submodule." + unit["repository"]
        expected[key + ".path"] = path
        expected[key + ".url"] = unit_url(unit)
        expected[key + ".branch"] = "main"
    same_paths(".gitmodules keys", actual, expected)
    for key, value in expected.items():
        if actual[key] != value:
            raise ValueError(f".gitmodules: {key} must be {value}")


def check_projection(path, sources, exempt, repo, revision):
    held, _ = tree(repo, revision)
    count = 0
    for name, digest in sources.items():
        if not name.startswith(path + "/"):
            continue
        rel = name[len(path) + 1:]
        if is_kit(rel) or name in exempt:
            continue
        count += 1
        if rel not in held:
            raise ValueError(f"absent from unit: {name}")
        if held[rel] != digest:
            raise ValueError(f"projected file differs: {name}")
    if not count:
        raise ValueError(f"{path}: no projected files to compare")
    return count


def check_unit(root, path, unit, args, sources, exempt, split):
    with tempfile.TemporaryDirectory() as work:
        if args.local:
            repo = root / path
            if not (repo / ".git").exists():
                raise ValueError("unit not initialized, run git submodule update --init --recursive")
            revision = "HEAD"
        else:
            repo = Path(work)
            git(repo, "init", "--quiet", "--bare")
            ref = unit["commit"] if args.pinned else "refs/heads/main"
            git(repo, "fetch", "--quiet", "--no-tags", "--depth", "1", unit_url(unit), ref)
            revision = "FETCH_HEAD"
        if not split:
            return check_projection(path, sources, exempt, repo, revision)
        actual = git(repo, "rev-parse", "--verify", revision + "^{commit}").strip()
        if actual != unit["commit"]:
            raise ValueError(f"{revision} is {actual}, expected {unit['commit']}")
        version = git(repo, "show", f"{revision}:version").strip()
        if version != unit["version"]:
            raise ValueError(f"unit version {version!r} differs from inventory {unit['version']!r}")
        return 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--framework", type=Path, default=Path("."))
    ap.add_argument("--rev", default="HEAD")
    ap.add_argument("--manifest", help="explicit inventory file, relative to the framework")
    ap.add_argument("--transforms", default="nilf.projection.json")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--pinned", action="store_true", help="fetch each exact pin instead of main")
    mode.add_argument("--local", action="store_true", help="check initialized unit HEADs offline")
    ap.add_argument("--only", help="limit unit lookups to one path, still checking the complete layout")
    args = ap.parse_args()
    root = args.framework.resolve()
    rev = git(root, "rev-parse", "--verify", "--end-of-options", args.rev + "^{commit}").strip()
    sources, links = tree(root, rev)
    split = bool(links) or ".gitmodules" in sources or "djinn.nilf.nildata" in sources
    if split and not args.manifest:
        units = inventory(git(root, "show", f"{rev}:nilf.units.json"))
    else:
        # The original monorepo predates the inventory and projection files.
        units = inventory((root / (args.manifest or "nilf.units.json")).read_text(encoding="utf-8"))
    if args.only is not None and args.only not in units:
        raise ValueError(f"unknown unit path: {args.only}")
    exempt = set()
    if split:
        check_layout(root, rev, units, links)
    else:
        spec = json.loads((root / args.transforms).read_text(encoding="utf-8"))
        exempt = {f"{unit}/{entry['file']}" for unit, entries in spec["transforms"].items()
                  for entry in entries}
    selected = [args.only] if args.only else sorted(units)
    count = 0
    errors = []
    for path in selected:
        try:
            count += check_unit(root, path, units[path], args, sources, exempt, split)
        except (ValueError, OSError) as error:
            errors.append(f"{path}: {error}")
    if errors:
        raise ValueError("\n".join(errors))
    target = "local HEAD" if args.local else "pinned commit" if args.pinned else "main"
    measure = "gitlinks and versions" if split else "projected files"
    print(f"units checked: {len(selected)}   comparing: {target}   {measure}: {count}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as error:
        sys.exit(f"source unit check failed: {error}")
