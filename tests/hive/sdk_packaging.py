#!/usr/bin/env python3
"""Regression tests for sealed SDKs with and without the Hivemind package."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from hive_sdk import HIVE_ARCHIVE, HIVE_SOURCES, NATIVE_SOURCES, _archive, validate_hive_zip, write_hive_zip

spec = importlib.util.spec_from_file_location("validator", ROOT / "scripts/validate-sdk.py")
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)


class HivePackagingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="hive sdk ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.sdk = self.root / "installed"
        self.sdk.mkdir()
        self.archive = self.sdk / HIVE_ARCHIVE

    def test_reproducible_explicit_inventory(self):
        write_hive_zip(ROOT, self.archive)
        first = self.archive.read_bytes()
        write_hive_zip(ROOT, self.archive)
        self.assertEqual(self.archive.read_bytes(), first)
        validate_hive_zip(self.archive)
        with zipfile.ZipFile(self.archive) as package:
            self.assertEqual(
                package.namelist(),
                sorted(
                    "hive/" + name
                    for name in (
                        "__init__.py",
                        "__main__.py",
                        "_rerun.py",
                        "author.py",
                        "arithmetic.py",
                        "returns.py",
                        "causes.py",
                        "data_session.py",
                        "incremental.py",
                        "provenance.py",
                        "_aiff.py",
                        "_text.py",
                        "_y4m.py",
                        "_avi.py",
                        "_riff.py",
                        "_view_probe.py",
                        "views.py",
                        "_raster.py",
                        "archive.py",
                        "data.py",
                        "debug.py",
                        "editor.py",
                        "frames.py",
                        "origins.py",
                        "graph.py",
                        "hvb.py",
                        "journal.py",
                        "profile.py",
                        "recover.py",
                        "regress.py",
                        "regression.py",
                        "live.py",
                        "session.py",
                        "stream.py",
                        "ui.py",
                        "visits.py",
                        "writer.py",
                        "README.md",
                        "native/hivepick.matrix",
                        "native/hivespan.matrix",
                        "native/hivespan.h",
                        "native/README.md",
                        "hive_opcodes.def",
                    )
                ),
            )
            for name, path in HIVE_SOURCES.items():
                self.assertEqual(package.read(name), (ROOT / path).read_bytes())

    def test_complete_native_sources_and_previous_profile_library(self):
        contents = {name: (ROOT / path).read_bytes() for name, path in HIVE_SOURCES.items()
                    if name not in NATIVE_SOURCES}
        self.archive.write_bytes(_archive(contents))
        validate_hive_zip(self.archive)
        with self.assertRaisesRegex(ValueError, "expected Hivemind files"):
            validate_hive_zip(self.archive, require_native=True)
        self.archive.write_bytes(_archive(dict(contents, **{NATIVE_SOURCES[0]: b"partial"})))
        with self.assertRaisesRegex(ValueError, "expected Hivemind files"):
            validate_hive_zip(self.archive)
        write_hive_zip(ROOT, self.archive)
        validate_hive_zip(self.archive, require_native=True)
        self.assertIn('item is "native"', (ROOT / "hive/djinn.nilf-hive.nildata").read_text())

    def test_sdk_sources_are_in_the_djinn_unit(self):
        manifest = (ROOT / "hive/djinn.nilf-hive.nildata").read_text(encoding="utf-8")
        items = {line.strip() for line in manifest.splitlines()}
        for source in HIVE_SOURCES.values():
            path = Path(source)
            if path.parent == Path("hive"):
                self.assertIn(f'item is "{path.name}"', items, source)

    def test_language_revision_outside_checkout(self):
        write_hive_zip(ROOT, self.archive)
        output = subprocess.check_output(
            [sys.executable, "-S", "-m", "hive", "--version"], cwd=self.root,
            env=dict(os.environ, PYTHONPATH=str(self.archive)), timeout=30)
        self.assertEqual(json.loads(output), {"language": "Hivemind", "revision": 1,
                                             "graph_version": 1, "extension": ".hvb"})

    def test_import_outside_checkout_without_modifying_sdk(self):
        write_hive_zip(ROOT, self.archive)
        original = self.archive.read_bytes()
        environment = dict(os.environ, PYTHONPATH=str(self.archive))
        for name in ("NIL_SDK", "PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX"):
            environment.pop(name, None)
        # Normal Python imports, with bytecode writes enabled, must leave the
        # sealed payload alone. Check both SDK discovery and an explicit override.
        consumer = """
from pathlib import Path
import os, sys
from hive import Graph, all_of, all_of_values, any_of, any_of_values, fn, kernel, unit
from hive.editor import _sdk_root
from hive.graph import OP
assert not sys.dont_write_bytecode
assert _sdk_root() == Path.cwd() / 'installed'
@fn
def distance(x):
    return (x < 0).select(-x, x)
assert unit(distance) == kernel('distance', ['x'], lambda x: (x < 0).select(-x, x))
assert unit(distance)[0] == OP['function_decl']
@fn
def guarded(x) -> bool:
    return any_of(x == 0, lambda: all_of(x > 0, lambda: 100 // x > 1))
assert unit(guarded)[0] == OP['function_decl']
@fn
def accepts(x) -> bool:
    return any_of_values(x == 0, all_of_values(x > 1, x < 5))
main = Graph()
main.ret(main.apply(accepts, args=(main.call(distance, -3),)).select(0, 1))
assert unit(distance, accepts, main).endswith(bytes(main))
os.environ['NIL_SDK'] = str(Path.cwd())
assert _sdk_root() == Path.cwd()
"""
        subprocess.run(
            [sys.executable, "-S", "-c", consumer],
            env=environment,
            cwd=self.root,
            check=True,
            timeout=30,
        )
        self.assertEqual(list(self.sdk.iterdir()), [self.archive])
        self.assertEqual(self.archive.read_bytes(), original)

    def test_reject_unexpected_members_and_stale_stage(self):
        write_hive_zip(ROOT, self.archive)
        write_hive_zip(ROOT, self.archive, check_existing=True)
        with zipfile.ZipFile(self.archive, "a") as package:
            package.writestr("hive/__pycache__/graph.pyc", b"cache")
        with self.assertRaisesRegex(ValueError, "expected Hivemind files"):
            validate_hive_zip(self.archive)
        with self.assertRaisesRegex(ValueError, "differs"):
            write_hive_zip(ROOT, self.archive, check_existing=True)
        self.archive.write_bytes(b"truncated")
        with self.assertRaisesRegex(ValueError, "invalid hive.zip"):
            validate_hive_zip(self.archive)

    def test_legacy_and_current_layout(self):
        for d in ("docs", "nilstd", "nillib/native"):
            (self.sdk / d).mkdir(parents=True)
        for name in validator.REQUIRED_TOOLS:
            tool = self.sdk / validator.executable_name(name)
            tool.touch(mode=0o755)
        for name in (
            "manifest.json",
            "LICENSE",
            "nillib/native/libnil.a",
            "nillib/native/libnil.so",
        ):
            (self.sdk / name).touch()

        def check():
            errors = validator.root_layout_errors(self.sdk)
            files, dirs = validator.inventory_tree(self.sdk, errors)
            validator.validate_exact_layout(self.sdk, files, dirs, errors)
            return errors

        profiler = self.sdk / validator.executable_name("nilprofile")
        self.assertTrue(any("hive.zip" in error for error in check()))
        previous = _archive({name: (ROOT / path).read_bytes() for name, path in HIVE_SOURCES.items()
                             if name not in NATIVE_SOURCES and name not in ("hive/data_session.py", "hive/incremental.py", "hive/provenance.py",
                                             "hive/_aiff.py", "hive/_text.py", "hive/_y4m.py",
                                             "hive/_avi.py", "hive/_riff.py", "hive/_view_probe.py", "hive/views.py",
                                             "hive/_raster.py", "hive/archive.py",
                                             "hive/data.py", "hive/profile.py", "hive/frames.py", "hive/writer.py",
                                             "hive/origins.py", "hive/regress.py", "hive/regression.py",
                                             "hive/visits.py", "hive/causes.py", "hive/arithmetic.py", "hive/returns.py")})
        self.archive.write_bytes(previous)
        self.assertTrue(any("expected Hivemind files" in error for error in check()))
        profiler.unlink()
        self.assertTrue(any("nilprofile" in error for error in check()))
        (self.sdk / validator.executable_name("nilcc")).unlink()
        self.assertEqual(check(), [])
        self.archive.unlink()
        self.assertEqual(check(), [])
        write_hive_zip(ROOT, self.archive)
        self.assertTrue(any("expected Hivemind files" in error for error in check()))
        profiler.touch(mode=0o755)
        self.assertEqual(check(), [])
        self.archive.write_bytes(b"invalid")
        self.assertTrue(any("hive.zip" in error for error in check()))
        self.archive.rename(self.sdk / "unlisted.zip")
        self.assertTrue(any("unlisted.zip" in error for error in check()))

    def test_manifest_declares_archive_only_if_sealed(self):
        layout = {
            "tools": ".",
            "compiled_standard_library": "nillib",
            "standard_library_source": "nilstd",
            "documentation": "docs",
        }
        records = []
        manifest = {
            "schema": "nil.sdk.v1",
            "source": {"revision": "0" * 40, "worktree_dirty": False},
            "host": {"system": "test", "machine": "test"},
            "build": {"type": "Release", "llvm": "OFF"},
            "qualification": {},
            "layout": layout,
            "tools": [],
            "native_runtime": {},
            "native_shared_runtime": {},
            "native_freestanding_runtime": {},
            "standard_library": {},
            "documentation": {},
            "payload": {"files": records},
        }

        def check():
            errors = []
            validator.validate_manifest_metadata(manifest, errors)
            return errors

        self.assertEqual(check(), [])
        records.append({"path": HIVE_ARCHIVE})
        self.assertTrue(check())
        layout["hivemind"] = HIVE_ARCHIVE
        self.assertEqual(check(), [])
        records.clear()
        self.assertTrue(check())


if __name__ == "__main__":
    unittest.main()
