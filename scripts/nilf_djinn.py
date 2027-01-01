#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Assemble a pinned NIL checkout and delegate to the Execute Djinn driver."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import platform
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nilf_units as units
from nilf_workload import package_ai

ROOT = units.ROOT
KIT_REVISION = "b1544f1ca078d34c90cca51ac9e07c5f2b9795e1"
KIT_URL = "https://github.com/exec-software/exec.git"
ACTIONS = ("setup", "inspect", "check", "build", "test", "ci", "package", "sdk")


def verify_kit(kit: Path) -> Path:
    driver = kit / ".execute/djinn.an"
    if (not (kit / ".git").exists() or driver.resolve() != driver
            or not driver.is_file() or not os.access(driver, os.X_OK)
            or Path(units.git(kit, "rev-parse", "--show-toplevel")).resolve() != kit
            or units.git(kit, "rev-parse", "HEAD") != KIT_REVISION
            or units.git(kit, "status", "--porcelain", "--untracked-files=all", "--", ".execute")
            or units.git(kit, "ls-files", "--others", "--", ".execute")):
        raise ValueError(f"Expected a clean Execute kit at {KIT_REVISION} in {kit}. "
                         "Preserve local work and select a clean checkout with DJINN_KIT.")
    return driver


def ensure_kit(offline: bool) -> Path:
    supplied = os.environ.get("DJINN_KIT")
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    kit = Path(supplied) if supplied else cache / "execute" / "djinn" / KIT_REVISION
    if not kit.is_absolute() or kit.is_symlink():
        raise ValueError("Use an absolute, non-symlink kit directory")
    kit = kit.resolve()
    if not kit.exists():
        if supplied or offline:
            raise ValueError(f"Missing pinned Execute kit in {kit}. Set DJINN_KIT or run ./djinn setup online.")
        print(f"Fetching Execute at {KIT_REVISION}.", flush=True)
        kit.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Publish only a verified cache. An interrupted transfer is safe to retry.
        with tempfile.TemporaryDirectory(dir=kit.parent) as workspace:
            stage = Path(workspace) / "kit"
            subprocess.run(["git", "init", "-q", str(stage)], check=True)
            subprocess.run(["git", "-C", str(stage), "-c", "protocol.allow=never",
                            "-c", "protocol.https.allow=always", "fetch", "--quiet",
                            "--depth=1", "--no-tags", "--no-recurse-submodules",
                            KIT_URL, KIT_REVISION], check=True)
            subprocess.run(["git", "-C", str(stage), "checkout", "--quiet", "--detach",
                            KIT_REVISION], check=True)
            verify_kit(stage)
            if not kit.exists():
                stage.rename(kit)
    return verify_kit(kit)


def managed_directory(root: Path, *folders: str) -> Path:
    output = root
    for name in (".execute", "djinn-void", *folders):
        output /= name
        if output.is_symlink():
            raise ValueError("Djinn output must use real directories")
        output.mkdir(mode=0o700, exist_ok=True)

    return output


def verify_archive(repo: Path, revision: str, label: str, archive: Path) -> None:
    """Require each source file once, with its pinned bytes and Git mode."""
    expected = {}
    for record in units.git(repo, "ls-tree", "-rz", revision).split("\0"):
        if not record:
            continue
        fields, path = record.split("\t", 1)
        if path == ".gitignore" or path.startswith(".github/"):
            continue
        mode, kind, oid = fields.split()
        if kind != "blob" or mode not in ("100644", "100755"):
            raise ValueError(f"{label}: unsupported source entry {path}")
        expected[f"{label}/{path}"] = (int(mode, 8) & 0o777, oid)

    # Read from the archive without extracting it. Removing each match also
    # rejects duplicate members. Compare against Git, independent of the
    # project's packageFiles selection and any export-time transformations.
    with tarfile.open(archive, "r:gz") as package:
        for member in package:
            if not member.isfile() or member.name not in expected:
                raise ValueError(f"{label}: unexpected package member {member.name}")
            mode, oid = expected.pop(member.name)
            if member.mode != mode:
                raise ValueError(f"{label}: incorrect file mode for {member.name}")
            digest = hashlib.sha1(f"blob {member.size}\0".encode(), usedforsecurity=False)
            with package.extractfile(member) as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != oid:
                raise ValueError(f"{label}: changed package content for {member.name}")
    if expected:
        raise ValueError(f"{label}: missing package files: {', '.join(sorted(expected))}")


def source_packages(root: Path, driver: Path, entries: dict) -> None:
    """Export the exact pins into temporary directories and collect the archives."""
    output = managed_directory(root, "sources")
    with tempfile.TemporaryDirectory(dir=output) as workspace:
        stage = Path(workspace)
        archives = []
        for mount, entry in entries.items():
            project = entry["repository"].removeprefix("exec-")
            label = f'{project}-{entry["version"]}'
            # A private Git index avoids touching the developer's index, exporting
            # ignored files, or leaving a build directory inside the source unit.
            source = stage / project
            source.mkdir()
            env = dict(os.environ, GIT_INDEX_FILE=str(stage / f"{project}.index"))
            subprocess.run(["git", "read-tree", entry["commit"]], cwd=root / mount,
                           env=env, check=True)
            subprocess.run(["git", "checkout-index", "--all", f"--prefix={source}/"],
                           cwd=root / mount, env=env, check=True)
            subprocess.run([driver, "package", "--project", source], cwd=root, check=True)
            archive = source / ".execute/djinn-void/packages" / f"{label}.tar.gz"
            verify_archive(root / mount, entry["commit"], label, archive)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            archives.append((archive, digest))
        # A failed unit leaves the previous set of archives untouched.
        for archive, digest in archives:
            destination = output / archive.name
            archive.replace(destination)
            print(f"{digest}  {destination.relative_to(root)}", flush=True)


def arguments(argv):
    parser = argparse.ArgumentParser(
        prog="./djinn", allow_abbrev=False,
        description="Fetch missing pinned components and build NIL. The default action is build.")
    parser.add_argument("action", choices=ACTIONS, nargs="?", default="build")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--project", default=".", metavar="MOUNT",
                       help="a registered directory such as nilcompiler or framework/nilcheck")
    scope.add_argument("--all-units", action="store_true", help="package every source unit separately")
    scope.add_argument("--workload", choices=("ai",), help="package a standalone SDK workload")
    parser.add_argument("--offline", action="store_true", help="require all sources and the kit locally")
    args = parser.parse_args(argv)
    if args.workload and args.action != "package":
        parser.error("--workload requires package")
    if args.all_units and args.action != "package":
        parser.error("--all-units requires package")
    if args.project != "." and (args.project not in units.UNITS or args.action in ("setup", "sdk")):
        parser.error("select a registered source unit for a driver action")
    return args


def run(args) -> int:
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("The pinned Djinn bundle requires x86-64 Linux. "
                         "Use python3 scripts/nilf_units.py init and the native build on other hosts.")
    rows = units.verify(ROOT, initialize=not args.offline)
    print(f"Verified {len(rows)} NIL source units.", flush=True)
    driver = ensure_kit(args.offline)
    if args.action == "setup":
        print(f"Verified Execute {KIT_REVISION}.")
        return 0
    if args.action == "sdk":
        # Reuse Djinn's build directory, preserving the SDK's qualification gates.
        # The SDK publishes a symlink to an immutable generation. Keep that
        # generated directory link outside the next source audit.
        output = managed_directory(ROOT)
        if not (os.environ.get("NIL_BUILD_DIR") or os.environ.get("NY_BUILD_DIR")):
            os.environ["NIL_BUILD_DIR"] = str(output)
        if not (os.environ.get("NIL_SDK_DIR") or os.environ.get("NY_SDK_DIR")):
            os.environ["NIL_SDK_DIR"] = str(output / "sdk")
        subprocess.run([driver, "inspect", "--project", ROOT], cwd=ROOT, check=True)
        subprocess.run([ROOT / "scripts/build-sdk.sh"], cwd=ROOT, check=True)
        return 0
    if args.workload:
        build = managed_directory(ROOT, "cmake")
        output = managed_directory(ROOT, "packages")
        subprocess.run([driver, "build", "--project", ROOT], cwd=ROOT, check=True)
        package_ai(ROOT, build, output)
    elif args.action == "package" and (args.all_units or args.project != "."):
        source_packages(ROOT, driver, rows if args.all_units else {args.project: rows[args.project]})
    else:
        subprocess.run([driver, args.action, "--project", ROOT / args.project], cwd=ROOT, check=True)
    return 0


def main(argv=None) -> int:
    args = arguments(argv)
    # Hooks and callers may be operating inside a different Git worktree.
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"):
        os.environ.pop(key, None)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ.setdefault("GIT_TERMINAL_PROMPT", "0")
    os.environ.setdefault("CMAKE_BUILD_PARALLEL_LEVEL", "4")
    if args.offline:
        # The package resolver tests clone disposable local repositories.
        # Preserve stricter caller limits while disabling network transports.
        allowed = os.environ.get("GIT_ALLOW_PROTOCOL", "file").split(":")
        os.environ.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="file" if "file" in allowed else "")
    try:
        return run(args)
    except subprocess.CalledProcessError as exc:
        print(f"djinn: {Path(exc.cmd[0]).name} failed with status {exc.returncode}", file=sys.stderr)
        return exc.returncode if exc.returncode > 0 else 128 - exc.returncode
    except (ValueError, OSError, tarfile.TarError, EOFError, subprocess.TimeoutExpired) as exc:
        print(f"djinn: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
