# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Exercise the installed manual independently of a working Git checkout."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


BUILDER = Path(__file__).resolve().parents[1] / "scripts/build-docs.py"
REDIRECT = "<!-- nilf-guide-redirect -->"
GUIDES = {
    "docs/tools/testing.md": "niltest/docs/tools/testing.md",
    "docs/standard-library/index.md": "nilstd/docs/standard-library/index.md",
}


class ManualTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="NIL source tree ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.output = self.root / "build/manual"
        self.write("readme.md", "# NIL\n\n[Manual](docs/README.md)\n")
        self.write("docs/README.md", "# Manual\n\n[Testing](tools/testing.md#cases)\n")
        self.write("release/THIRD_PARTY_NOTICES.txt", "notices")
        self.write("release/dependency-policy.json", "{}")
        self.mapping = self.write("docs/unit-guides.json", json.dumps(GUIDES))
        for name in GUIDES:
            self.write(name, "# Compatibility page\n\n" + REDIRECT + "\n")
        self.guide = self.write(GUIDES["docs/tools/testing.md"], """# Testing

## Cases

[Library](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/index.md?q=1&x=2#values)
[Parent](https://github.com/exec-software/exec-nilf/blob/master/docs/README.md)
[Pinned guide](https://github.com/exec-software/exec-nil-framework/blob/master/docs/README.md?view=docs#overview)
[Parent source](../../../tests/cases.cpp)
[Pinned source](https://github.com/exec-software/exec-nil-framework/blob/master/tests/a%20b.cpp?q=1&x=2#L3)
[Examples](https://github.com/exec-software/exec-nil-framework/tree/master/examples)
[Shell](https://github.com/exec-software/exec-nil-framework-shell)
[Webview](https://github.com/exec-software/exec-nil-framework-webview/blob/123abc/docs/platform-support.md)
[Source](../../main.cpp)
[Unrelated](https://example.org/docs/README.md)
[Different owner](https://github.com/other/exec-nil-framework/blob/master/docs/README.md)
[Different project](https://github.com/exec-software/exec-nil-framework-other)

`git is "https://github.com/exec-software/exec-nil-framework-webview.git"`

`href="example.md"`
""")
        self.write(GUIDES["docs/standard-library/index.md"], "# Library\n\n## Values\n")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def build(self, *, success=False):
        # Invalid input must fail before Pandoc runs or any old output is removed.
        sentinel = self.write("build/manual/previous", "previous")
        result = subprocess.run(
            [sys.executable, "-B", str(BUILDER), "--repo-root", str(self.root),
             "--output", str(self.output), "--pandoc", "pandoc" if success else sys.executable],
            text=True, capture_output=True, timeout=60,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(sentinel.exists())
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(sentinel.read_text(), "previous")
            self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    @unittest.skipUnless(shutil.which("pandoc"), "Pandoc required to render the manual")
    def test_packaged_guides_and_cross_repository_links(self):
        self.build(success=True)
        home = (self.output / "index.html").read_text(encoding="utf-8")
        testing = (self.output / "tools/testing.html").read_text(encoding="utf-8")
        library = (self.output / "standard-library/index.html").read_text(encoding="utf-8")
        self.assertIn('href="tools/testing.html#cases"', home)
        self.assertIn('href="../standard-library/index.html?q=1&amp;x=2#values"', testing)
        self.assertIn('href="../index.html"', testing)
        self.assertIn('href="../index.html?view=docs#overview"', testing)
        parent = "https://github.com/exec-software/exec-nilf"
        self.assertIn(f'href="{parent}/blob/master/tests/cases.cpp"', testing)
        self.assertIn(f'href="{parent}/blob/master/tests/a%20b.cpp?q=1&amp;x=2#L3"', testing)
        self.assertIn(f'href="{parent}/tree/master/examples"', testing)
        self.assertIn(f'href="{parent}-shell"', testing)
        self.assertIn(f'href="{parent}-webview/blob/123abc/docs/platform-support.md"', testing)
        self.assertIn(f'git is "{parent}-webview.git"', testing)
        self.assertIn('href="https://github.com/exec-software/exec-nilf-test/blob/main/main.cpp"', testing)
        self.assertIn('href="https://example.org/docs/README.md"', testing)
        self.assertIn('href="https://github.com/other/exec-nil-framework/blob/master/docs/README.md"', testing)
        self.assertIn('href="https://github.com/exec-software/exec-nil-framework-other"', testing)
        self.assertIn('<code>href="example.md"</code>', testing)
        self.assertIn('id="values"', library)
        self.assertNotIn("Compatibility page", testing + library)
        self.assertEqual((self.output / "release/THIRD_PARTY_NOTICES.txt").read_text(), "notices")

    def test_missing_or_duplicate_mappings(self):
        for value in ("{}", "[]", "{", '{"path": "a", "path": "b"}'):
            with self.subTest(value=value):
                self.mapping.write_text(value, encoding="utf-8")
                self.assertIn("unit-guides.json", self.build())

    def test_only_exact_guide_paths_under_known_units(self):
        for value in ("../testing.md", "other/docs/tools/testing.md", "niltest/docs/../testing.md",
                      "niltest/docs/unrelated.md", str(self.guide), None):
            with self.subTest(value=value):
                self.mapping.write_text(json.dumps({**GUIDES, "docs/tools/testing.md": value}))
                self.assertIn("invalid unit guide", self.build())

    def test_missing_and_redirected_component_sources(self):
        self.guide.unlink()
        self.assertIn("missing or unsafe", self.build())
        self.guide.write_text(REDIRECT + "\n")
        self.assertIn("complete unit guide", self.build())

    def test_linked_directory_cannot_substitute_a_guide(self):
        directory = self.guide.parent
        other = directory.rename(self.root / "replacement")
        try:
            directory.symlink_to(other, target_is_directory=True)
        except OSError as error:
            self.skipTest(str(error))
        self.assertIn("missing or unsafe", self.build())


if __name__ == "__main__":
    unittest.main()
