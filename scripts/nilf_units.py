#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Initialize and verify the public source units pinned by NIL Framework."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


# New sources require review here as well as a gitlink and package entry.
UNITS = {
    "aperture": "exec-nilf-aperture",
    "framework/nilcheck": "exec-nilf-check",
    "goblin": "exec-nilf-goblin",
    "hive": "exec-nilf-hive",
    "nilagent": "exec-nilf-agent",
    "nilaix": "exec-nilf-aix",
    "nilassembler": "exec-nilf-assembler",
    "nilbuild": "exec-nilf-build",
    "nilcompiler": "exec-nilf-compiler",
    "nildebugger": "exec-nilf-debugger",
    "nilinterpreter": "exec-nilf-interpreter",
    "nillinker": "exec-nilf-linker",
    "nillsp": "exec-nilf-lsp",
    "nilnotebook": "exec-nilf-notebook",
    "nilprofile": "exec-nilf-profile",
    "nilruntime-freestanding": "exec-nilf-runtime-freestanding",
    "nilschema": "exec-nilf-schema",
    "nilstd": "exec-nilf-std",
    "niltest": "exec-nilf-test",
    "sdkinstaller": "exec-nilf-sdk-installer",
    "vscode": "exec-nilf-vscode"
}

ROOT = Path(__file__).resolve().parents[1]
VERSION = re.compile(r"v[1-9][0-9]*(?:-rc\.[1-9][0-9]*)?")


def url(name: str) -> str:
    return f"https://github.com/exec-software/{name}.git"


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], encoding="utf-8").rstrip("\n")


def declaration() -> str:
    """Only registered HTTPS sources, without custom update commands."""
    return "".join(
        f'[submodule "{name}"]\n\tpath = {mount}\n\turl = {url(name)}\n\tbranch = main\n'
        for mount, name in UNITS.items()
    )


def read_file(root: Path, path: str) -> str:
    source = root / path
    if source.resolve() != source or not source.is_file():
        raise ValueError(f"Expected a regular file at {path}")
    return source.read_text(encoding="utf-8")


def project_fields(canon: str, name: str):
    """Walk the simple project declarations used during bootstrap, before Djinn is available."""
    lines = [line.strip() for line in canon.splitlines() if line.strip()]
    if lines[:2] != ["nildata 1", "object"] or lines[-1:] != ["end object"]:
        raise ValueError(f"Invalid Djinn project for {name}")
    stack = []
    for line in lines[2:-1]:
        if line in ("end object", "end array"):
            if not stack or not stack.pop().endswith(" is an " + line.split()[-1]):
                raise ValueError(f"Invalid Djinn nesting for {name}")
        else:
            yield tuple(stack), line
            if line.endswith((" is an array", " is an object")):
                stack.append(line)
    if stack:
        raise ValueError(f"Unclosed Djinn field for {name}")


def validate_mounts(canon: str) -> None:
    """Only the root project's direct build.units list selects component inputs."""
    build = "build is an object"
    units = "units is an array"
    fields = list(project_fields(canon, "djinn.nilf.nildata"))
    builds = [line for path, line in fields if not path and line.startswith("build ")]
    lists = [line for path, line in fields if path == (build,) and line.startswith("units ")]
    items = [line for path, line in fields if path == (build, units)]
    expected = [f'item is "{mount}"' for mount in UNITS]
    if builds != [build] or lists != [units] or sorted(items) != sorted(expected):
        raise ValueError("Review djinn.nilf.nildata against the NIL unit list")


def validate_pins(inventory: str, modules: str, links: dict[str, str], project: str) -> dict:
    validate_mounts(project)
    if modules != declaration():
        raise ValueError("Review .gitmodules against the public NIL unit registry")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate field in nilf.units.json")
            result[key] = value
        return result

    data = json.loads(inventory, object_pairs_hook=unique)
    if not isinstance(data, dict) or set(data) != set(UNITS):
        raise ValueError("Unit inventory does not match the registry")
    if links.keys() != UNITS.keys():
        raise ValueError("Unexpected, missing or unpinned Git submodule")
    for mount, name in UNITS.items():
        entry = data[mount]
        fields = {"repository", "commit", "version"}
        if not isinstance(entry, dict) or set(entry) not in (fields, fields | {"target"}):
            raise ValueError(f"Invalid unit entry for {mount}")
        if "target" in entry and entry["target"] != mount:
            raise ValueError(f"Unexpected CMake target for {mount}")
        if (entry["repository"] != name or entry["commit"] != links[mount]
                or not re.fullmatch(r"[0-9a-f]{40}", links[mount])):
            raise ValueError(f"Repository or Git pin mismatch for {mount}")
        if not isinstance(entry["version"], str) or not VERSION.fullmatch(entry["version"]):
            raise ValueError(f"Expected a rolling version for {mount}")
    return data


def pins(root: Path) -> dict:
    links = {}
    for record in git(root, "ls-files", "-s", "-z").split("\0"):
        if not record:
            continue
        metadata, path = record.split("\t", 1)
        mode, commit, stage = metadata.split()
        if stage != "0":
            raise ValueError("Resolve index conflicts before selecting packages")
        if mode == "160000":
            links[path] = commit
    return validate_pins(read_file(root, "nilf.units.json"), read_file(root, ".gitmodules"),
                         links, read_file(root, "djinn.nilf.nildata"))


def verify_unit(child: Path, entry: dict) -> None:
    name = entry["repository"]
    if child.resolve() != child or not child.is_dir() or not (child / ".git").exists():
        raise ValueError(f"Missing {name}. Run python3 scripts/nilf_units.py init")
    if Path(git(child, "rev-parse", "--show-toplevel")).resolve() != child:
        raise ValueError(f"Expected a separate checkout for {name}")
    if git(child, "rev-parse", "HEAD") != entry["commit"]:
        raise ValueError(f"Wrong revision for {name}. Preserve local work before updating.")
    if git(child, "status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none"):
        raise ValueError(f"Uncommitted changes in {name}. Commit in the unit first.")
    if (child / ".gitmodules").exists() or (child / ".gitmodules").is_symlink():
        raise ValueError(f"Unexpected nested modules in {name}")
    version = entry["version"]
    if read_file(child, "version").removesuffix("\n") != version:
        raise ValueError(f"Version mismatch for {name}")
    project = name.removeprefix("exec-")
    canon = read_file(child, f"djinn.{project}.nildata")
    # Only the direct fields of the project define its identity. Djinn
    # checks the complete document before checking or packaging sources.
    direct = [line for path, line in project_fields(canon, name) if not path]
    for key, value in (("schema", "djinn.project.v1"), ("name", project), ("version", version)):
        fields = [line for line in direct if line.startswith(key + " ")]
        if fields != [f'{key} is "{value}"']:
            raise ValueError(f"Djinn {key} mismatch for {name}")


def verify(root: Path = ROOT, *, initialize: bool = False) -> dict:
    root = root.resolve()
    entries = pins(root)
    missing = []
    for mount, name in UNITS.items():
        child = root / mount
        if child.resolve() != child or (child.exists() and not child.is_dir()):
            raise ValueError(f"Unsafe unit directory for {mount}")
        if not child.exists() or not any(child.iterdir()):
            missing.append(mount)
        else:
            verify_unit(child, entries[mount])
    if missing:
        if not initialize:
            raise ValueError("Units are missing. Run python3 scripts/nilf_units.py init")
        command = ["git", "-C", str(root), "-c", "protocol.allow=never",
                   "-c", "protocol.https.allow=always", "-c", "submodule.recurse=false"]
        # A command-line submodule URL makes Git skip writing its local
        # registration. Check for overrides and let --init persist the
        # reviewed URLs, so later status and update commands see the units.
        for mount in missing:
            name = UNITS[mount]
            setting = subprocess.run(
                ["git", "-C", str(root), "config", "--get-all", f"submodule.{name}.url"],
                capture_output=True, text=True, check=False,
            )
            if setting.returncode != 1 and (
                setting.returncode != 0 or setting.stdout.splitlines() != [url(name)]
            ):
                raise ValueError(f"Unexpected Git URL override for {name}")
        print(f"Fetching {len(missing)} missing NIL source units at their recorded commits.", flush=True)
        try:
            subprocess.run(command + ["submodule", "update", "--init", "--checkout",
                                      "--jobs", "4", "--", *missing], check=True)
        except subprocess.CalledProcessError as exc:
            raise ValueError("Could not initialize the pinned source units") from exc
        for mount in missing:
            verify_unit(root / mount, entries[mount])
    return entries


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["init", "verify", "list"])
    args = parser.parse_args()
    try:
        if args.action == "list":
            for mount, row in pins(ROOT).items():
                print(row["repository"], row["version"], row["commit"], mount)
        else:
            checked = verify(initialize=args.action == "init")
            print(f"Verified {len(checked)} NIL source units.")
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"nilf: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
