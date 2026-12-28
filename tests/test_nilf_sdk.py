#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Check SDK source evidence against real local Git submodules."""

import hashlib
import unittest
from unittest.mock import patch

from test_nilf_units import MOUNT, REPO, SourceUnitFixture, git, units
from sdk_qualification import source_identity


class SDKSourceTests(SourceUnitFixture):
    def setUp(self):
        super().setUp()
        git(self.root, "commit", "-qm", "Framework with pinned unit")

    def test_clean_evidence_keeps_the_replay_fingerprint(self):
        revision = git(self.root, "rev-parse", "HEAD")
        expected = hashlib.sha256(revision.encode() + b"\0").hexdigest()
        with patch.object(units, "verify", wraps=units.verify) as checked:
            self.assertEqual(source_identity(self.root), {
                "revision": revision, "dirty": False, "fingerprint": expected,
            })
            checked.assert_called_once_with(self.root, initialize=False)

    def test_empty_mount_fails_without_fetching_even_when_git_is_clean(self):
        self.child.rename(self.home / "saved")
        self.child.mkdir()
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        with self.assertRaisesRegex(ValueError, "Units are missing"):
            source_identity(self.root)
        self.assertEqual(list(self.child.iterdir()), [])

    def test_local_git_ignore_setting_cannot_hide_component_changes(self):
        git(self.root, "config", f"submodule.{REPO}.ignore", "all")
        (self.child / "new.ny").write_text("local edit\n", encoding="utf-8")
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        with self.assertRaisesRegex(ValueError, "Uncommitted changes"):
            source_identity(self.root)

    def test_stale_build_list_cannot_qualify(self):
        self.root_canon.write_text(self.root_canon.read_text().replace(MOUNT, "other"))
        git(self.root, "commit", "-qam", "Stale Djinn mount")
        with self.assertRaisesRegex(ValueError, "Review djinn"):
            source_identity(self.root)

    def test_wrong_clean_revision_cannot_qualify(self):
        git(self.child, "commit", "--allow-empty", "-qm", "Unpinned local revision")
        with self.assertRaisesRegex(ValueError, "Wrong revision"):
            source_identity(self.root)

    def test_deleting_the_inventory_cannot_select_historical_mode(self):
        self.manifest.unlink()
        with self.assertRaisesRegex(ValueError, "nilf.units.json"):
            source_identity(self.root)


if __name__ == "__main__":
    unittest.main()
