#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Exercise the source-unit contract with local repositories and real gitlinks."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import nilf_units as units


MOUNT = "framework/nilcheck"
REPO = "exec-nilf-check"
VERSION = "v1-rc.1"
CANON = """nildata 1
object
  schema is "djinn.project.v1"
  name is "nilf-check"
  version is "v1-rc.1"
end object
"""


def git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True,
        text=True, timeout=20,
    ).stdout.strip()


def framework_project(mount):
    return (f'nildata 1\nobject\n  build is an object\n    units is an array\n'
            f'      item is "{mount}"\n    end array\n  end object\nend object\n')


class SourceUnitFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="NIL units ")
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.root = self.home / "framework checkout"
        self.child = self.root / MOUNT
        self.child.mkdir(parents=True)
        self.canon = self.child / "djinn.nilf-check.nildata"
        self.modules = self.root / ".gitmodules"
        self.manifest = self.root / "nilf.units.json"

        # Ignore developer Git settings, hooks and enclosing repository state.
        # Even a genuine failed submodule update must never contact a server.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(
            HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
            GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0",
            GIT_AUTHOR_NAME="Local fixture", GIT_COMMITTER_NAME="Local fixture",
            GIT_AUTHOR_EMAIL="fixture@example.invalid",
            GIT_COMMITTER_EMAIL="fixture@example.invalid",
        )
        for context in (patch.dict(os.environ, env, clear=True),
                        patch.dict(units.UNITS, {MOUNT: REPO}, clear=True)):
            context.start()
            self.addCleanup(context.stop)
        git(self.root, "init", "-q")
        git(self.child, "init", "-q")
        git(self.child, "remote", "add", "origin", units.url(REPO))
        self.root_canon = self.root / "djinn.nilf.nildata"
        self.root_canon.write_text(framework_project(MOUNT), encoding="utf-8")
        git(self.root, "add", "djinn.nilf.nildata")
        self.modules.write_text(units.declaration(), encoding="utf-8")
        (self.child / "version").write_text(VERSION + "\n", encoding="utf-8")
        self.canon.write_text(CANON, encoding="utf-8")
        self.pin_child()

    def pin_child(self):
        # Repin deliberate content changes so version/identity failures cannot
        # be explained by a stale parent index, stale pin or dirty checkout.
        git(self.child, "add", "--", ".")
        git(self.child, "commit", "-qm", "Local component fixture")
        self.revision = git(self.child, "rev-parse", "HEAD")
        self.entries = {MOUNT: {
            "repository": REPO, "commit": self.revision, "version": VERSION,
        }}
        self.write_pins(self.entries)
        git(self.root, "add", "--", ".gitmodules", "nilf.units.json", MOUNT)

    def write_pins(self, entries):
        self.manifest.write_text(json.dumps(entries) + "\n", encoding="utf-8")


class SourceUnitTests(SourceUnitFixture):
    def test_clean_nested_checkout_matches_the_index(self):
        self.assertEqual(units.url(REPO), "https://github.com/exec-software/exec-nilf-check.git")
        self.assertEqual(git(self.root, "ls-files", "-s", "--", MOUNT),
                         f"160000 {self.revision} 0\t{MOUNT}")
        self.assertEqual(units.pins(self.root), self.entries)
        self.assertEqual(units.verify(self.root), self.entries)

    def test_only_one_direct_build_units_list_can_select_mounts(self):
        valid = framework_project(MOUNT)
        item = f'item is "{MOUNT}"'
        for invalid in (valid.replace(MOUNT, "other"), valid.replace("build is", "other is"),
                        valid.replace(item, item + "\n" + item), valid.replace(item, ""),
                        valid.replace("units is", "units is an array\nend array\nunits is"),
                        valid.replace("build is", "nested is an object\nbuild is") + "end object\n"):
            with self.subTest(project=invalid):
                self.root_canon.write_text(invalid)
                with self.assertRaisesRegex(ValueError, "Review djinn"):
                    units.verify(self.root, initialize=True)

    def test_untrusted_declaration_is_rejected_before_initialization(self):
        official = units.declaration()
        for change in (official.replace(units.url(REPO), "https://example.invalid/check.git"),
                       official + "\tbranch = main\n"):
            with self.subTest(change=change):
                self.modules.write_text(change, encoding="utf-8")
                with self.assertRaises(ValueError):
                    units.pins(self.root)
                with self.assertRaises(ValueError):
                    units.verify(self.root, initialize=True)
        self.assertNotIn("submodule.", git(self.root, "config", "--local", "--list"))

    def test_inventory_requires_exact_mount_names_and_pin_fields(self):
        item = self.entries[MOUNT]
        for invalid in (
            {},
            {**self.entries, "unlisted": item},
            {MOUNT: {**item, "repository": "exec-nilf-unlisted"}},
            {MOUNT: {**item, "commit": "0" * 40}},
            {MOUNT: {**item, "version": "1.0.0"}},
            {MOUNT: {**item, "version": None}},
            {MOUNT: {**item, "branch": "main"}},
        ):
            with self.subTest(manifest=invalid):
                self.write_pins(invalid)
                with self.assertRaises(ValueError):
                    units.pins(self.root)

    def test_duplicate_fields_cannot_hide_a_pin(self):
        text = self.manifest.read_text(encoding="utf-8")
        self.manifest.write_text(text.replace('"version":', '"version": "v9", "version":'),
                                 encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate field"):
            units.pins(self.root)

    def test_local_url_override_is_rejected_before_download(self):
        self.child.rename(self.home / "saved")
        git(self.root, "config", f"submodule.{REPO}.url", "https://example.invalid/other.git")
        with self.assertRaisesRegex(ValueError, "URL override"):
            units.verify(self.root, initialize=True)
        self.assertFalse(self.child.exists())

    def test_checkout_without_gitlink_is_rejected(self):
        git(self.root, "update-index", "--force-remove", "--", MOUNT)
        with self.assertRaises(ValueError):
            units.pins(self.root)

    def test_clean_but_unpinned_revision_is_rejected(self):
        git(self.child, "commit", "--allow-empty", "-qm", "New local revision")
        self.assertEqual(git(self.child, "status", "--porcelain"), "")
        self.assertEqual(units.pins(self.root), self.entries)
        with self.assertRaises(ValueError):
            units.verify(self.root)

    def test_missing_or_empty_checkout_is_rejected(self):
        self.child.rename(self.home / "saved")
        with self.assertRaises(ValueError):
            units.verify(self.root)
        self.assertFalse(self.child.exists())
        self.child.mkdir()
        with self.assertRaises(ValueError):
            units.verify(self.root)

    def test_untracked_modified_and_staged_files_are_rejected(self):
        extra = self.child / "new source"
        extra.write_text("untracked\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            units.verify(self.root)
        extra.unlink()
        self.canon.write_text(CANON + "\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            units.verify(self.root)
        git(self.child, "add", "--", self.canon.name)
        with self.assertRaises(ValueError):
            units.verify(self.root)

    def test_version_mismatch_on_clean_pinned_checkout(self):
        (self.child / "version").write_text("v2\n", encoding="utf-8")
        self.pin_child()
        with self.assertRaises(ValueError):
            units.verify(self.root)

    def test_canon_must_describe_the_pinned_component(self):
        for value in ("djinn.project.v1", "nilf-check", VERSION):
            with self.subTest(value=value):
                self.canon.write_text(CANON.replace(value, "incorrect"), encoding="utf-8")
                self.pin_child()
                with self.assertRaises(ValueError):
                    units.verify(self.root)

    def test_canon_identity_must_come_from_the_top_level(self):
        for key, value in (("schema", "djinn.project.v1"), ("name", "nilf-check"),
                           ("version", VERSION)):
            with self.subTest(field=key):
                original = f'{key} is "{value}"'
                invalid = CANON.replace("  " + original + "\n", "")
                nested = f'  detail is an object\n    {original}\n  end object\n'
                self.canon.write_text(invalid.replace("end object", nested + "end object"),
                                      encoding="utf-8")
                self.pin_child()
                with self.assertRaises(ValueError):
                    units.verify(self.root)

    def test_linked_component_directory_is_rejected(self):
        saved = self.child.rename(self.home / "saved")
        try:
            self.child.symlink_to(saved, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"Directory symlinks unavailable: {error}")
        with self.assertRaises(ValueError):
            units.verify(self.root)

    def run_update(self, update):
        saved = self.child.rename(self.home / "saved")
        run = subprocess.run

        def offline(command, **options):
            if "submodule" in command and "update" in command:
                self.assertIn("--init", command)
                self.assertEqual(command[-1], MOUNT)
                return update(command, saved)
            return run(command, **options)

        with patch.object(subprocess, "run", side_effect=offline):
            return units.verify(self.root, initialize=True)

    def test_failed_update_cannot_pass_verification(self):
        attempts = []

        def failed(command, saved):
            attempts.append(command)
            raise subprocess.CalledProcessError(1, command)

        with self.assertRaises(ValueError):
            self.run_update(failed)
        self.assertEqual(len(attempts), 1)
        self.assertFalse(self.child.exists())

    def test_initialized_checkout_is_verified(self):
        def restore(command, saved):
            saved.rename(self.child)
            return subprocess.CompletedProcess(command, 0)

        self.assertEqual(self.run_update(restore), self.entries)

        def incomplete(command, saved):
            restore(command, saved)
            self.canon.unlink()
            return subprocess.CompletedProcess(command, 0)

        with self.assertRaises(ValueError):
            self.run_update(incomplete)


if __name__ == "__main__":
    unittest.main()
