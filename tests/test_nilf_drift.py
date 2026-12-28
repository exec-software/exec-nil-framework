#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Offline component release and historical import checks."""

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import check_unit_drift as drift
import nilf_units as units
from test_nilf_units import framework_project


MOUNT = "framework/nilcheck"
NAME = "exec-nilf-check"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True, timeout=15).strip()


class DriftTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="NIL drift ")
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        self.framework = home / "core"
        self.unit = home / NAME
        self.manifest = self.framework / "nilf.units.json"
        self.transforms = home / "transforms.json"
        self.transforms.write_text('{"transforms":{}}', encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(HOME=str(home), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_ALLOW_PROTOCOL="file", GIT_AUTHOR_NAME="Fixture", GIT_COMMITTER_NAME="Fixture",
                   GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid")
        for context in (patch.dict(os.environ, env, clear=True),
                        patch.dict(units.UNITS, {MOUNT: NAME}, clear=True),
                        patch.object(drift, "unit_url", return_value=self.unit.as_uri())):
            context.start()
            self.addCleanup(context.stop)

        self.unit.mkdir()
        git(self.unit, "init", "-q", "-b", "main")
        (self.unit / "version").write_text("v1-rc.1\n")
        (self.unit / "djinn.nilf-check.nildata").write_text(
            'nildata 1\nobject\n  schema is "djinn.project.v1"\n  name is "nilf-check"\n'
            '  version is "v1-rc.1"\nend object\n')
        (self.unit / "code").write_text("one")
        git(self.unit, "add", ".")
        git(self.unit, "commit", "-qm", "First release")
        self.pin = git(self.unit, "rev-parse", "HEAD")

        path = self.framework / MOUNT
        path.mkdir(parents=True)
        git(self.framework, "init", "-q")
        (path / "code").write_text("one")
        git(self.framework, "add", ".")
        git(self.framework, "commit", "-qm", "Before the split")
        self.legacy = git(self.framework, "rev-parse", "HEAD")
        git(self.framework, "rm", "-q", "-r", MOUNT)
        (self.framework / ".gitmodules").write_text(units.declaration())
        self.project = self.framework / "djinn.nilf.nildata"
        self.project.write_text(framework_project(MOUNT))
        self.entry = {"repository": NAME, "commit": self.pin, "version": "v1-rc.1"}
        self.record()

    def record(self):
        self.manifest.write_text(json.dumps({MOUNT: self.entry}))
        git(self.framework, "add", ".gitmodules", "nilf.units.json", "djinn.nilf.nildata")
        git(self.framework, "update-index", "--add", "--cacheinfo", f"160000,{self.pin},{MOUNT}")
        git(self.framework, "commit", "-qm", "Select unit")
        return git(self.framework, "rev-parse", "HEAD")

    def check(self, *args):
        with patch.object(sys, "argv", ["check", "--framework", str(self.framework), *args]), \
                contextlib.redirect_stdout(io.StringIO()) as report:
            status = drift.main()
            self.report = report.getvalue()
            return status

    def test_independent_release_is_reported_without_failing_the_pin(self):
        self.assertEqual(self.check("--tracking"), 0)
        (self.unit / "code").write_text("two")
        git(self.unit, "commit", "-qam", "Next release")
        self.assertEqual(self.check(), 0)
        self.assertIn("main ", self.report)
        self.assertEqual(self.check("--pinned"), 0)
        self.assertNotIn("main ", self.report)
        self.assertEqual(self.check("--tracking"), 0)
        self.assertIn("main ", self.report)
        self.assertIn(self.pin, git(self.framework, "ls-files", "--stage", MOUNT))
        self.assertFalse((self.framework / MOUNT / ".git").exists())

    def test_checks_requested_commit_before_fetching(self):
        original = git(self.framework, "rev-parse", "HEAD")
        self.entry["commit"] = "0" * 40
        self.record()
        self.assertEqual(self.check("--rev", original, "--pinned"), 0)
        with patch.object(drift, "unit_url") as remote:
            with self.assertRaisesRegex(ValueError, "pin mismatch"):
                self.check()
            remote.assert_not_called()

    def test_only_the_selected_revisions_build_list_is_used(self):
        original = git(self.framework, "rev-parse", "HEAD")
        self.project.write_text(framework_project("other"))
        self.record()
        self.assertEqual(self.check("--rev", original), 0)
        with patch.object(drift, "unit_url") as remote:
            with self.assertRaisesRegex(ValueError, "Review djinn"):
                self.check()
            remote.assert_not_called()

    def test_no_empty_unit_scope_or_empty_projection(self):
        with self.assertRaisesRegex(ValueError, "Unknown unit"):
            self.check("--only", "")
        self.transforms.write_text(json.dumps({"transforms": {MOUNT: [{"file": "code"}]}}))
        with patch.object(drift, "unit_url") as remote:
            with self.assertRaisesRegex(ValueError, "no projected files"):
                self.check("--pinned", "--rev", self.legacy, "--transforms", str(self.transforms))
            remote.assert_not_called()

    def test_published_version_must_match_inventory(self):
        self.entry["version"] = "v2"
        self.record()
        with self.assertRaisesRegex(ValueError, "Version mismatch"):
            self.check("--pinned", "--only", MOUNT)

    def test_historical_comparison_still_reads_source_blobs(self):
        self.assertEqual(self.check("--pinned", "--rev", self.legacy,
                                    "--transforms", str(self.transforms)), 0)

    def test_historical_comparison_catches_lost_executable_bit(self):
        # Write the mode in the Git index so this works even on hosts
        # without a POSIX executable bit.
        git(self.unit, "update-index", "--chmod=+x", "code")
        git(self.unit, "commit", "-qm", "Change only the script mode")
        self.entry["commit"] = git(self.unit, "rev-parse", "HEAD")
        self.record()
        self.assertEqual(self.check("--pinned", "--rev", self.legacy,
                                    "--transforms", str(self.transforms)), 1)

    def test_old_tools_refuse_to_replace_work(self):
        source = self.unit / "code"
        source.write_text("uncommitted")
        project = ["--transforms", self.transforms, "--published", self.unit.parent,
                   "--out", self.unit.parent]
        reconcile = ["--base", self.legacy, "--head", self.legacy,
                     "--apply", "--units", self.unit.parent]
        for tool, message, args in [
            ("project_units", "pre-split", ["--rev", "HEAD", *project]),
            ("project_units", "Refusing to replace", ["--rev", self.legacy, *project]),
            ("reconcile_units", "gitlinks", reconcile),
        ]:
            with self.subTest(tool=tool, message=message):
                result = subprocess.run(
                    [sys.executable, "-I", "-B", SCRIPTS / (tool + ".py"),
                     "--framework", self.framework, "--manifest", self.manifest, *args],
                    capture_output=True, text=True, timeout=15)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(source.read_text(), "uncommitted")
                self.assertFalse((self.framework / MOUNT / "code").exists())


if __name__ == "__main__":
    unittest.main()
