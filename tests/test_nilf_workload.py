#!/usr/bin/env python3
# Copyright (C) 2008 - 2027 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Exercise the standalone AI workload with a local CMake install fixture."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hive_sdk import HIVE_SOURCES, write_hive_zip
from nilf_workload import package_ai


VERSION = "1.2.3-rc.4"
LABEL = f"nilf-ai-v{VERSION}-linux-x86_64"
PROGRAMS = {"hivepick", "nilinterpreter", "nilprofile"}


@unittest.skipUnless(os.name == "posix", "Fixture tools use POSIX shell scripts")
class WorkloadTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="nilf workload ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.build, self.component, self.output = (self.root / name for name in
                                                  ("build", "install", "packages"))
        for folder in (self.build, self.component, self.output):
            folder.mkdir()
        (self.root / "VERSION").write_text(VERSION + "\n")
        self.cache = self.build / "CMakeCache.txt"
        self.cache.write_text("NIL_BUILD_HIVEPICK:INTERNAL=ON\n")
        for name in HIVE_SOURCES.values():
            source = self.root / name
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_text(name)
        write_hive_zip(self.root, self.component / "hive.zip")
        for name in ("hivepick.nil", "hivepick.matrix", "hivespan.matrix", "hivespan.h",
                     "hivespan.o", "README.md", "LICENSE"):
            (self.component / name).write_bytes(name.encode())
        for name in PROGRAMS:
            self.tool(self.component / name)

    def tool(self, path, version=VERSION):
        path.write_text('#!/bin/sh\ntest "$#" = 1 && test "$1" = --version || exit 1\n'
                        f'echo "{path.name} {version}"\n')
        path.chmod(0o700)

    def package(self, change=None):
        run = subprocess.run

        def install(args, **kwargs):
            if args[0] != "cmake":
                return run(args, **kwargs)
            stage = args[4]
            self.assertEqual(args, ["cmake", "--install", self.build, "--prefix", stage,
                                    "--component", "Hivemind"])
            self.assertEqual(kwargs, {"cwd": self.root, "check": True})
            shutil.copytree(self.component, stage, dirs_exist_ok=True)
            if change:
                change(stage)

        with patch("subprocess.run", side_effect=install), contextlib.redirect_stdout(io.StringIO()):
            return package_ai(self.root, self.build, self.output)

    def test_reproducible_archive_has_matching_manifest_and_modes(self):
        for agent in (False, True):
            if agent:
                self.tool(self.component / "nilagent")
                with self.cache.open("a") as cache:
                    cache.write("NIL_BUILD_EXPERIMENTAL_TOOLS:BOOL=ON\n")
            archive = self.package()
            self.assertEqual(archive, self.output / (LABEL + ".tar.gz"))
            first = archive.read_bytes()
            self.assertEqual(first, self.package().read_bytes())
            files = {p.name: p.read_bytes() for p in self.component.iterdir()}
            with tarfile.open(archive) as package:
                names = sorted(files) + ["workload.json"]
                self.assertEqual(package.getnames(), [f"{LABEL}/{name}" for name in names])
                manifest = json.load(package.extractfile(f"{LABEL}/workload.json"))
                self.assertEqual(manifest["version"], VERSION)
                self.assertEqual(manifest["schema"], "nilf.workload.v1")
                self.assertEqual((manifest["workload"], manifest["host"]), ("ai", "linux-x86_64"))
                self.assertEqual(manifest["hive"]["freestanding"]["symbol"], "hivespan__owner")
                self.assertEqual(set(manifest["files"]), set(files))
                for member in package:
                    name = Path(member.name).name
                    executable = name in PROGRAMS or name == "nilagent"
                    self.assertTrue(member.isfile())
                    self.assertEqual((member.mode, member.mtime, member.uid, member.gid),
                                     (0o755 if executable else 0o644, 0, 0, 0))
                    if name != "workload.json":
                        data = package.extractfile(member).read()
                        self.assertEqual(data, files[name])
                        self.assertEqual(manifest["files"][name], {
                            "bytes": len(data), "executable": executable,
                            "sha256": hashlib.sha256(data).hexdigest()})

    def test_invalid_installs_leave_previous_archive_intact(self):
        previous = self.package()
        original = previous.read_bytes()

        def link(stage):
            (stage / "LICENSE").unlink()
            (stage / "LICENSE").symlink_to(self.component / "LICENSE")

        for problem, change in (
            ("inventory.*hivespan.o", lambda s: (s / "hivespan.o").unlink()),
            ("inventory.*hive.zip", lambda s: (s / "hive.zip").unlink()),
            ("inventory.*nilagent", lambda s: self.tool(s / "nilagent")),
            ("regular file.*hivepick.nil", lambda s: (s / "hivepick.nil").write_bytes(b"")),
            ("regular file.*LICENSE", link),
            ("hivepick version", lambda s: self.tool(s / "hivepick", "0.0.1")),
            ("invalid hive.zip", lambda s: (s / "hive.zip").write_bytes(b"not a zip")),
            ("hive.zip differs", lambda s: (self.root / "hive/profile.py").write_text("updated")),
        ):
            with self.subTest(problem=problem):
                with self.assertRaisesRegex(ValueError, problem):
                    self.package(change)
                self.assertEqual(previous.read_bytes(), original)
                self.assertEqual(list(self.output.iterdir()), [previous])

    def test_unavailable_backend_and_invalid_version_stop_before_install(self):
        previous = self.package()
        original = previous.read_bytes()
        self.cache.write_text("NIL_ENABLE_LLVM:BOOL=ON\nNIL_BUILD_HIVEPICK:INTERNAL=OFF\n")
        with patch("subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "LLVM"):
                package_ai(self.root, self.build, self.output)
            self.cache.write_text("NIL_BUILD_HIVEPICK:INTERNAL=ON\n")
            (self.root / "VERSION").write_text("unreleased")
            with self.assertRaisesRegex(ValueError, "product version"):
                package_ai(self.root, self.build, self.output)
        run.assert_not_called()
        self.assertEqual(previous.read_bytes(), original)
        self.assertEqual(list(self.output.iterdir()), [previous])


if __name__ == "__main__":
    unittest.main()
