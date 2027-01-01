#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Test first-use orchestration with local Git repositories and a recording driver."""
import contextlib
import io
import os
from pathlib import Path
import tarfile
import unittest
from unittest.mock import patch

from test_nilf_units import MOUNT, SourceUnitFixture, git
import nilf_djinn as launcher


@unittest.skipUnless(os.name == "posix", "The launcher uses a POSIX driver")
class LauncherTests(SourceUnitFixture):
    def setUp(self):
        super().setUp()
        self.kit = self.home / "Execute kit"
        self.driver = self.kit / ".execute/djinn.an"
        self.driver.parent.mkdir(parents=True)
        self.driver.write_text("""#!/bin/sh
set -eu
printf '%s\\n' "$@" > "$HOME/calls"
if test "$1" = package; then
    test "$GIT_ALLOW_PROTOCOL" = file
    test ! -e "$3/.git"
    test ! -e "$3/ignored"
    destination="$3/.execute/djinn-void/packages"
    mkdir -p "$destination"
    python3 - "$3" "$destination" <<'PACKAGE'
import os, sys, tarfile
from pathlib import Path
source, output = map(Path, sys.argv[1:])
label = "nilf-check-v1-rc.1"
fault = os.environ.get("FIXTURE_PACKAGE")
with tarfile.open(output / (label + ".tar.gz"), "w:gz") as package:
    for file in (source / "version", source / "djinn.nilf-check.nildata"):
        file.chmod(0o644)  # Djinn normalizes the checkout umask.
        if file.name == "version":
            if fault == "omit":
                continue
            if fault == "change":
                file.write_text("different")
            if fault == "mode":
                file.chmod(0o755)
            if fault == "repeat":
                package.add(file, arcname=label + "/" + file.name)
        package.add(file, arcname=label + "/" + file.name)
PACKAGE
fi
exit "${DRIVER_STATUS:-0}"
""", encoding="utf-8")
        self.driver.chmod(0o755)
        git(self.kit, "init", "-q")
        git(self.kit, "add", ".")
        git(self.kit, "commit", "-qm", "Recording driver")
        self.pin = git(self.kit, "rev-parse", "HEAD")
        self.calls = self.home / "calls"
        self.output = self.root / ".execute/djinn-void"
        os.environ["DJINN_KIT"] = str(self.kit)
        os.environ["XDG_CACHE_HOME"] = str(self.home / "cache")
        for key in ("NIL_SDK_DIR", "NY_SDK_DIR", "NIL_BUILD_DIR", "NY_BUILD_DIR",
                    "DRIVER_STATUS", "FIXTURE_PACKAGE"):
            os.environ.pop(key, None)
        for context in (patch.object(launcher, "ROOT", self.root),
                        patch.object(launcher, "KIT_REVISION", self.pin),
                        patch.object(launcher.platform, "system", return_value="Linux"),
                        patch.object(launcher.platform, "machine", return_value="x86_64")):
            context.start()
            self.addCleanup(context.stop)

    def invoke(self, *args, status=0):
        stream = io.StringIO()
        with contextlib.redirect_stderr(stream), contextlib.redirect_stdout(stream):
            result = launcher.main(list(args))
        self.assertEqual(result, status, stream.getvalue())
        return stream.getvalue()

    def test_setup_and_default_build_reuse_the_same_kit(self):
        self.invoke("setup")
        self.assertFalse(self.calls.exists())
        self.invoke()
        self.assertEqual(self.calls.read_text().splitlines(), ["build", "--project", str(self.root)])
        self.invoke("test", "--offline", "--project", MOUNT)
        self.assertEqual(self.calls.read_text().splitlines(), ["test", "--project", str(self.child)])

    def test_missing_offline_inputs_do_not_trigger_downloads(self):
        del os.environ["DJINN_KIT"]
        self.assertIn("Missing pinned Execute", self.invoke("--offline", status=1))
        self.assertFalse((self.home / "cache").exists())
        self.child.rename(self.home / "saved")
        self.assertIn("Units are missing", self.invoke("--offline", status=1))
        self.assertFalse(self.child.exists())
        self.assertFalse(self.calls.exists())

    def test_offline_allows_local_fixtures_only_with_caller_permission(self):
        os.environ["GIT_ALLOW_PROTOCOL"] = "https:file"
        self.invoke("--offline")
        self.assertEqual(os.environ["GIT_ALLOW_PROTOCOL"], "file")
        os.environ["GIT_ALLOW_PROTOCOL"] = "https"
        self.invoke("--offline")
        self.assertEqual(os.environ["GIT_ALLOW_PROTOCOL"], "")

    def test_stale_manifest_or_dirty_component_stops_before_dispatch(self):
        original = self.root_canon.read_text()
        self.root_canon.write_text(original.replace(MOUNT, "nilcompiler"))
        self.assertIn("Review djinn", self.invoke(status=1))
        self.root_canon.write_text(original)
        self.canon.write_text("work in progress")
        self.assertIn("Uncommitted", self.invoke("build", status=1))
        self.assertEqual(self.canon.read_text(), "work in progress")
        self.assertFalse(self.calls.exists())

    def test_modified_driver_untracked_provider_and_unpinned_kit_are_rejected(self):
        self.driver.write_text("#!/bin/sh\nexit 0\n")
        self.assertIn("clean Execute", self.invoke("setup", status=1))
        git(self.kit, "restore", ".execute")
        extra = self.driver.with_name("untracked.py")
        extra.touch()
        self.assertIn("clean Execute", self.invoke("setup", status=1))
        extra.unlink()
        git(self.kit, "commit", "--allow-empty", "-qm", "Unpinned kit")
        self.assertIn("clean Execute", self.invoke("setup", status=1))
        self.assertFalse(self.calls.exists())

    def test_source_archive_uses_only_the_pin_and_preserves_the_previous_result(self):
        (self.child / ".gitignore").write_text("/ignored\n")
        self.pin_child()
        (self.child / "ignored").write_text("local")
        archive = self.output / "sources/nilf-check-v1-rc.1.tar.gz"
        self.assertIn(archive.name, self.invoke("package", "--project", MOUNT, "--offline"))
        with tarfile.open(archive) as package:
            self.assertEqual(package.extractfile("nilf-check-v1-rc.1/version").read(), b"v1-rc.1\n")
        self.invoke("package", "--all-units", "--offline")
        self.assertEqual(git(self.child, "status", "--porcelain"), "")
        self.assertFalse((self.child / ".execute").exists())
        archive.write_text("previous result")
        os.environ["DRIVER_STATUS"] = "23"
        self.invoke("package", "--all-units", "--offline", status=23)
        self.assertEqual(archive.read_text(), "previous result")
        self.assertEqual(list(archive.parent.iterdir()), [archive])

    def test_incomplete_or_changed_archive_preserves_previous_package(self):
        self.invoke("package", "--all-units", "--offline")
        archive = self.output / "sources/nilf-check-v1-rc.1.tar.gz"
        previous = archive.read_bytes()
        for fault, message in (("omit", "missing package files"), ("change", "changed package content"),
                               ("mode", "incorrect file mode"), ("repeat", "unexpected package member")):
            with self.subTest(fault=fault), patch.dict(os.environ, FIXTURE_PACKAGE=fault):
                self.assertIn(message, self.invoke("package", "--all-units", "--offline", status=1))
                self.assertEqual(archive.read_bytes(), previous)
                self.assertEqual(list(archive.parent.iterdir()), [archive])

    def test_sdk_uses_generated_storage_and_respects_explicit_destinations(self):
        script = self.root / "scripts/build-sdk.sh"
        script.parent.mkdir()
        script.write_text('#!/bin/sh\nprintf "%s\\n" "$NIL_BUILD_DIR" "$NIL_SDK_DIR" > "$HOME/sdk"\n')
        script.chmod(0o755)
        self.invoke("sdk", "--offline")
        self.assertEqual((self.home / "sdk").read_text().splitlines(),
                         [str(self.output), str(self.output / "sdk")])
        other = self.home / "SDK destination"
        os.environ["NIL_SDK_DIR"] = str(other)
        self.invoke("sdk", "--offline")
        self.assertEqual((self.home / "sdk").read_text().splitlines()[-1], str(other))

    def test_ai_workload_uses_the_pinned_build_and_dedicated_component(self):
        with patch.object(launcher, "package_ai") as package:
            self.invoke("package", "--workload", "ai", "--offline")
            self.assertEqual(self.calls.read_text().splitlines(), ["build", "--project", str(self.root)])
            package.assert_called_once_with(self.root, self.output / "cmake", self.output / "packages")
            os.environ["DRIVER_STATUS"] = "1"
            self.invoke("package", "--workload", "ai", status=1)
            self.assertEqual(package.call_count, 1)

    def test_linked_output_and_bad_scopes_are_rejected(self):
        (self.root / ".execute").symlink_to(self.home, target_is_directory=True)
        self.assertIn("real directories", self.invoke("package", "--all-units", status=1))
        for args in (["build", "--workload", "ai"], ["package", "--workload", "all"],
                     ["package", "--workload", "ai", "--all-units"],
                     ["package", "--workload", "ai", "--project", MOUNT],
                     ["build", "--all-units"], ["package", "--project", "../other"],
                     ["sdk", "--project", MOUNT], ["package", "--project", MOUNT, "--all-units"]):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.invoke(*args)
        self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
