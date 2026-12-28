#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Exercise the drift command with two disposable Git repositories, offline."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CHECK = Path(__file__).resolve().parents[2] / "scripts/check_unit_drift.py"
MOUNT = "framework/tool"


class UnitDriftTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.framework = root / "framework"
        self.unit = root / "exec-nilf-tool.git"
        self.env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=str(root / "gitconfig"), GIT_ALLOW_PROTOCOL="file")
        for repo in (self.framework, self.unit):
            repo.mkdir()
            self.git(repo, "init", "-q")
            self.git(repo, "config", "user.name", "Local test")
            self.git(repo, "config", "user.email", "local@example.invalid")
        self.git(root, "config", "--global", f"url.{root.as_uri()}/.insteadOf",
                 "https://github.com/exec-software/")
        (self.unit / "source").write_text("original")
        (self.unit / "readme.md").write_text("unit guide")
        self.pin = self.commit(self.unit)
        self.manifest = {MOUNT: {"repository": "exec-nilf-tool", "commit": self.pin}}
        self.git(self.framework, "update-index", "--add", "--cacheinfo",
                 f"160000,{self.pin},{MOUNT}")
        self.git(self.framework, "commit", "-qm", "Pin unit")

    def git(self, repo, *args):
        return subprocess.check_output(["git", *args], cwd=repo, env=self.env, text=True).strip()

    def commit(self, repo):
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-qm", "Change files")
        return self.git(repo, "rev-parse", "HEAD")

    def check(self, *args, error=None):
        (self.framework / "nilf.units.json").write_text(json.dumps(self.manifest))
        result = subprocess.run([sys.executable, "-I", CHECK, *args], cwd=self.framework,
                                env=self.env, capture_output=True, text=True)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_default_branch_advanced_but_pin_is_still_published(self):
        self.assertIn("gitlinks compared: 1", self.check())
        (self.unit / "readme.md").write_text("updated guide")
        tip = self.commit(self.unit)
        self.check("--only", MOUNT, error=f"default branch {tip} differs from pin {self.pin}")
        self.assertIn("gitlinks compared: 1", self.check("--pinned"))

    def test_selected_revision_and_inventory_must_agree(self):
        (self.unit / "source").write_text("changed")
        tip = self.commit(self.unit)
        self.git(self.framework, "update-index", "--cacheinfo", f"160000,{tip},{MOUNT}")
        self.git(self.framework, "commit", "-qm", "Advance gitlink only")
        self.check("--pinned", error=f"gitlink {tip} differs from pin {self.pin}")
        self.check("--rev", "HEAD^", "--pinned")
        self.manifest["extra"] = self.manifest.pop(MOUNT)
        self.check(error="gitlinks and inventory disagree")
        self.check("--only", "absent", error="unknown unit")

    def test_unpublished_pin(self):
        self.manifest[MOUNT]["repository"] = "exec-nilf-missing"
        self.check("--pinned", error="cannot fetch")

    def test_legacy_revision_compares_files_and_rejects_empty_scope(self):
        self.git(self.framework, "rm", "--cached", "-q", MOUNT)
        folder = self.framework / MOUNT
        folder.mkdir(parents=True)
        (folder / "source").write_text("original")
        (folder / "readme.md").write_text("framework guide")
        (folder / "adapted").write_text("transformed")
        (self.framework / "nilf.projection.json").write_text(json.dumps(
            {"transforms": {MOUNT: [{"file": "adapted"}]}}))
        good = self.commit(self.framework)
        (folder / "source").write_text("changed")
        self.commit(self.framework)
        self.check(error="source: differs from the unit")
        self.assertIn("projected files compared: 1", self.check("--pinned", "--rev", good))
        (folder / "source").unlink()
        self.commit(self.framework)
        self.check(error="no projected files")


if __name__ == "__main__":
    unittest.main()
