#!/usr/bin/env python3
"""Package mixed Ny/Matrix libraries and consume their source and binary forms."""

from __future__ import annotations

import argparse
import importlib.util
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from sdk_sources import is_source, module_declarations, module_artifact_path


def load_script(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PACKAGER = load_script("package-sdk")
VALIDATOR = load_script("validate-sdk")
OPTIONS = None


class MatrixSourceTests(unittest.TestCase):
    def test_compiler_host_uses_staged_target_and_manifest_spelling(self):
        compiler = Path("stage with spaces").absolute() / PACKAGER.executable_name("nilcompiler")
        for report, system, machine in (
            ("linux/x86_64", "Linux", "x86_64"),
            ("linux/arm64", "Linux", "aarch64"),
            ("linux/riscv64", "Linux", "riscv64"),
            ("freebsd/x86_64", "FreeBSD", "x86_64"),
            ("macos/x86_64", "Darwin", "x86_64"),
            ("macos/arm64", "Darwin", "arm64"),
            ("windows/x86_64", "Windows", "AMD64"),
            ("windows/arm64", "Windows", "ARM64"),
        ):
            with self.subTest(report=report), mock.patch.object(PACKAGER.platform, "system", return_value=system), \
                    mock.patch.object(PACKAGER.platform, "machine", return_value="other-python-architecture"), \
                    mock.patch.object(PACKAGER.subprocess, "run") as run:
                run.return_value.stdout = report + "\n"
                self.assertEqual(PACKAGER.compiler_host(compiler), {"system": system, "machine": machine})
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0], [str(compiler), "--print-target"])
                self.assertTrue(run.call_args.kwargs["check"])
                self.assertTrue(0 < run.call_args.kwargs["timeout"] <= 60)

    def test_compiler_host_rejects_invalid_reports_and_failed_probes(self):
        with mock.patch.object(PACKAGER.platform, "system", return_value="Linux"), \
                mock.patch.object(PACKAGER.subprocess, "run") as run:
            for report in ("", "unknown", "linux/unknown", "linux/arm64/extra", " linux/x86_64",
                           "linux/x86_64\nlinux/arm64\n", "linux/x86_64\n\n", "linux/x86_64\x00"):
                with self.subTest(report=report), self.assertRaisesRegex(ValueError, "--print-target"):
                    run.return_value.stdout = report
                    PACKAGER.compiler_host(OPTIONS.compiler)
            run.return_value.stdout = "macos/arm64"
            with self.assertRaisesRegex(ValueError, "does not match"):
                PACKAGER.compiler_host(OPTIONS.compiler)
            for failure in (subprocess.CalledProcessError(1, "nilcompiler"),
                            subprocess.TimeoutExpired("nilcompiler", 15)):
                run.side_effect = failure
                with self.assertRaises(type(failure)):
                    PACKAGER.compiler_host(OPTIONS.compiler)

    def test_real_staged_compiler_host(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-host-") as temporary:
            compiler = Path(temporary) / PACKAGER.executable_name("nilcompiler")
            shutil.copy2(OPTIONS.compiler, compiler)
            report = self.run_command([compiler, "--print-target"], compiler.parent).stdout.strip()
            system, arch = report.split("/")
            with mock.patch.object(PACKAGER.platform, "machine", return_value="not-the-compiler"):
                host = PACKAGER.compiler_host(compiler)
            self.assertEqual(host["system"], PACKAGER.platform.system())
            self.assertEqual("macos" if host["system"] == "Darwin" else host["system"].lower(), system)
            self.assertEqual({"AMD64": "x86_64", "ARM64": "arm64", "aarch64": "arm64"}.get(
                host["machine"], host["machine"]), arch)

    def test_extensions(self):
        for source in ("page.ny", "page.matrix", "page.mat", "page.MATRIX", "page.MAT", "page.NY"):
            self.assertTrue(is_source(source), source)
        for source in ("page.matrix.bak", "page.txt", "page.nil", "matrix"):
            self.assertFalse(is_source(source), source)

    def test_matrix_declarations_preserve_identity(self):
        self.assertEqual(module_declarations("BoOk Demo.long-name::detail !!! comment\n", ".matrix"), {"Demo.long_name.detail"})
        self.assertEqual(module_declarations("LiBrArY Demo::`text`\n", ".mat"), {"Demo.text"})
        self.assertEqual(module_declarations("book\nDemo.name.\nvalue another is 1\n", ".matrix"), {"Demo.name"})
        self.assertEqual(module_declarations("book Demo\n::\nlibrary\n", ".matrix"), {"Demo.library"})
        self.assertEqual(module_declarations("book Demo.one; library Demo.two\n", ".matrix"), {"Demo.one", "Demo.two"})

    def test_comments_literals_and_imports_are_not_declarations(self):
        source = '''!!! book fake.comment
book actual.library
read everything from other.library
value quote is "book fake.quote !!! begin text"
value message is BeGiN TeXt
book fake.raw
!!! end text
    EnD    TeXt
value `library` is 1
'''
        self.assertEqual(module_declarations(source, ".matrix"), {"actual.library"})
        self.assertEqual(module_declarations("!!! begin text\nbook actual.book\n", ".mat"), {"actual.book"})
        # A comment after the opener prevents a raw block in the real lexer.
        self.assertEqual(module_declarations("value x is begin text !!! comment\nbook actual.book\n", ".matrix"), {"actual.book"})

    def test_standard_aliases_have_one_identity(self):
        self.assertEqual(module_declarations("# module ignored\nmodule ny.lang.math # comment\npackage nil.std.math\n", ".ny"), {"nil.std.math"})
        self.assertEqual(module_declarations("book ny.lang.math\nlibrary nil.std.math\n", ".matrix"), {"nil.std.math"})
        self.assertEqual(module_artifact_path("nil.std.core").as_posix(), "core.nil")
        self.assertEqual(module_artifact_path("ny.lang.core").as_posix(), "core.nil")
        self.assertEqual(module_artifact_path("ny.lang.nydata").as_posix(), "nildata.nil")
        self.assertEqual(module_artifact_path("nil.std.nydata").as_posix(), "nildata.nil")
        self.assertEqual(module_artifact_path("nil.std.nydata_extra").as_posix(), "nydata_extra.nil")
        self.assertEqual(module_artifact_path("demo.core").as_posix(), "demo/core.nil")
        self.assertEqual(module_artifact_path("ny.language.core").as_posix(), "ny/language/core.nil")

    def test_layout_source_allowlist(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-layout-") as temporary:
            root = Path(temporary)
            files = {"nilstd/page" + suffix: root / ("page" + suffix)
                     for suffix in (".ny", ".matrix", ".mat", ".MATRIX", ".txt")}
            errors = []
            VALIDATOR.validate_exact_layout(root, files, {"nilstd"}, errors)
            source_errors = [error for error in errors if "nilstd contains a non-source" in error]
            self.assertEqual(source_errors, ["nilstd contains a non-source file: nilstd/page.txt"])

    def test_multiple_books_and_unrepresentable_names_fail_closed(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-source-") as temporary:
            root = Path(temporary)
            source = root / "multiple.matrix"
            source.write_text("book demo.one\nbook demo.two\n", encoding="utf-8", newline='\n')
            with self.assertRaisesRegex(SystemExit, "multiple logical modules"):
                PACKAGER.logical_module_name(source, root)
            source.write_text("book `bad name`\n", encoding="utf-8", newline='\n')
            with self.assertRaisesRegex(SystemExit, "cannot be represented"):
                PACKAGER.logical_module_name(source, root)

    def run_command(self, command, cwd):
        environment = os.environ.copy()
        for name in ("NY_LIBRARY_PATH", "NIL_LIBRARY_PATH", "NY_STDLIB_PATH", "NIL_STDLIB_PATH", "NY_LEX_DUMP", "NIL_LEX_DUMP", "NY_PARSE_TRACE", "NIL_PARSE_TRACE"):
            environment.pop(name, None)
        result = subprocess.run([str(item) for item in command], cwd=cwd, env=environment,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, f"command failed: {command}\n{result.stdout}{result.stderr}")
        return result

    def make_stage(self, root, sources):
        stage = root / "stage"
        nilstd = stage / "nilstd"
        for name, contents in sources.items():
            path = nilstd / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(contents, encoding="utf-8", newline='\n')
        runtime = stage / OPTIONS.runtime.name
        shutil.copyfile(OPTIONS.runtime, runtime)
        shared = stage / OPTIONS.shared_runtime.name
        shutil.copyfile(OPTIONS.shared_runtime, shared)
        modules, count = PACKAGER.compile_standard_library(OPTIONS.compiler, nilstd, stage, runtime, shared)
        files = {path.relative_to(stage).as_posix(): path for path in stage.rglob("*") if path.is_file()}
        artifacts = [path for key, path in files.items() if key.startswith("nillib/") and key.endswith(".nil")]
        manifest = {"format": PACKAGER.nil_library_format({PACKAGER.nil_library_version(path) for path in artifacts}),
                    "strictly_type_checked": True, "source_file_count": count,
                    "logical_module_count": len(modules), "compiled_module_count": len(modules),
                    "artifact_file_count": len(artifacts), "modules": modules}
        errors = []
        VALIDATOR.validate_standard_library(manifest, files, errors)
        self.assertEqual(errors, [])
        self.assertEqual(count, len(sources))
        self.assertFalse(runtime.exists())
        self.assertFalse(shared.exists())
        self.assertTrue((stage / "nillib" / "native" / shared.name).is_file())
        self.assertTrue((stage / "nillib" / "native" / OPTIONS.runtime.name).is_file())
        # Matrix sources must participate in manifest completeness checks.
        files["nilstd/unmapped.matrix"] = next(iter(files.values()))
        errors = []
        VALIDATOR.validate_standard_library(manifest, files, errors)
        self.assertTrue(any("manifest source mapping differs" in error for error in errors))
        return stage, modules

    def consume(self, root, stage, ny_source, matrix_source, expected):
        for route in ("source", "binary"):
            isolated = root / route
            isolated.mkdir()
            library = isolated / "library"
            shutil.copytree(stage / ("nilstd" if route == "source" else "nillib"), library)
            for suffix, contents in ((".ny", ny_source), (".matrix", matrix_source)):
                source = isolated / ("consumer" + suffix)
                source.write_text(contents, encoding="utf-8", newline='\n')
                output = isolated / ("program-" + suffix[1:] + ".nil")
                self.run_command([OPTIONS.compiler, "--no-stdlib", "--no-bundle", "-I", library,
                                  "--output", output, source], isolated)
                result = self.run_command([OPTIONS.interpreter, output], isolated)
                self.assertEqual(result.stdout, expected)
                if OPTIONS.native:
                    executable = isolated / ("native-" + suffix[1:] + (".exe" if os.name == "nt" else ""))
                    self.run_command([OPTIONS.compiler, "--no-stdlib", "--native", "-I", library,
                                      "--output", executable, source], isolated)
                    result = self.run_command([executable], isolated)
                    self.assertEqual(result.stdout, expected)

    def test_mixed_library_packaging_and_consumers(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-mixed-") as temporary:
            root = Path(temporary)
            stage, modules = self.make_stage(root, {
                "demo/mixed/package.ny": "package demo.mixed\nimport demo.mixed.matrix_page\nimport demo.mixed.short\npub fn ny_answer() -> i32\nreturn 1\nend fn\n",
                "demo/mixed/matrix-page.matrix": "BoOk demo.mixed !!! same NIL module as the Ny page\npublic matrix-answer returns override integer begin paragraph\ngive 40\nend paragraph\n",
                "demo/mixed/short.mat": "book demo.mixed\npublic short-answer returns override integer begin paragraph\ngive 1\nend paragraph\n",
            })
            self.assertEqual([module["name"] for module in modules], ["demo.mixed"])
            self.consume(root, stage,
                         "import demo.mixed\nfn main() -> i32\nprintln(ny_answer() + matrix_answer() + short_answer())\nreturn 0\nend fn\n",
                         "book consumer.entry\nread everything from demo.mixed\nmain returns override integer begin paragraph\nsay (ny-answer with nothing) plus (matrix-answer with nothing) plus (short-answer with nothing)\ngive 0\nend paragraph\n",
                         "42\n")

    def test_matrix_only_packaging_and_consumers(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-matrix-") as temporary:
            root = Path(temporary)
            stage, modules = self.make_stage(root, {
                "demo/matrix-only.mat": "book demo.matrix-only\npublic matrix-answer returns override integer begin paragraph\ngive 42\nend paragraph\n",
            })
            self.assertEqual([module["name"] for module in modules], ["demo.matrix_only"])
            self.consume(root, stage,
                         "import demo.matrix_only\nfn main() -> i32\nprintln(matrix_answer())\nreturn 0\nend fn\n",
                         "book consumer.entry\nread everything from demo.matrix-only\nmain returns override integer begin paragraph\nsay matrix-answer with nothing\ngive 0\nend paragraph\n",
                         "42\n")

    def test_standard_flat_namespace_and_legacy_consumers(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-namespace-") as temporary:
            root = Path(temporary)
            stage, modules = self.make_stage(root, {
                "sample/package.ny": "package nil.std.sample\nimport ny.lang.sample.part\npub fn ny_answer() -> i32\nreturn 1\nend fn\n",
                "sample/part.matrix": "book ny.lang.sample\npublic matrix-answer returns override integer begin paragraph\ngive 41\nend paragraph\n",
            })
            self.assertEqual([module["name"] for module in modules], ["nil.std.sample"])
            self.assertEqual(modules[0]["artifact"]["path"], "nillib/sample.nil")
            self.assertFalse((stage / "nillib" / "ny").exists())
            self.assertFalse((stage / "nillib" / "nil").exists())
            self.consume(root, stage,
                         "import nil.std.sample\nimport ny.lang.sample\nfn main() -> i32\nprintln(ny::lang::sample::ny_answer() + nil::std::sample::matrix_answer())\nprintln(\"ny.lang remains text\")\nreturn 0\nend fn\n",
                         "book consumer.entry\nread everything from ny.lang.sample\nread everything from nil.std.sample\nmain returns override integer begin paragraph\nsay (ny.lang.sample::ny-answer with nothing) plus (nil.std.sample::matrix-answer with nothing)\nsay \"ny.lang remains text\"\ngive 0\nend paragraph\n",
                         "42\nny.lang remains text\n")

    def test_colliding_source_aliases_are_rejected(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-collision-") as temporary:
            root = Path(temporary)
            stage = root / "stage"
            nilstd = stage / "nilstd"
            nilstd.mkdir(parents=True)
            (nilstd / "part.ny").write_text("module demo.shared\npub fn ny_answer() -> i32\nreturn 1\nend fn\n", encoding="utf-8", newline='\n')
            (nilstd / "part.matrix").write_text("book demo.shared\npublic matrix-answer returns override integer begin paragraph\ngive 2\nend paragraph\n", encoding="utf-8", newline='\n')
            runtime = stage / OPTIONS.runtime.name
            shutil.copyfile(OPTIONS.runtime, runtime)
            with self.assertRaisesRegex(SystemExit, "artifacts collide"):
                PACKAGER.compile_standard_library(OPTIONS.compiler, nilstd, stage, runtime)
            self.assertFalse((stage / "nillib").exists())
            self.assertTrue(runtime.exists())

    def test_published_library_inherits_access_without_exposing_private_build(self):
        masks = (0o022, 0o027, 0o077) if os.name != "nt" else (None,)
        for mask in masks:
            with self.subTest(umask=mask), tempfile.TemporaryDirectory(prefix="nil-sdk-access-") as temporary:
                root = Path(temporary)
                destination_root = root / "stage/nillib"
                copied = []
                original_copy = shutil.copyfile

                def observe_copy(source, destination, *args, **kwargs):
                    source, destination = Path(source), Path(destination)
                    publishing = destination.is_relative_to(destination_root)
                    if publishing:
                        private = next(parent for parent in source.parents
                                       if parent.name.startswith(".nillib.stage."))
                        self.assertEqual(private.parent, root / "stage")
                        if os.name != "nt":
                            self.assertEqual(stat.S_IMODE(private.stat().st_mode), 0o700)
                        copied.append(destination)
                    result = original_copy(source, destination, *args, **kwargs)
                    if publishing:
                        self.assertEqual(PACKAGER.sha256(source), PACKAGER.sha256(destination), destination)
                    return result

                previous = os.umask(mask) if mask is not None else None
                try:
                    with mock.patch.object(PACKAGER.shutil, "copyfile", side_effect=observe_copy):
                        stage, unused = self.make_stage(root, {
                            "demo/nested/answer.matrix": "book demo.nested\npublic answer returns override integer begin paragraph\ngive 42\nend paragraph\n",
                        })
                finally:
                    if previous is not None:
                        os.umask(previous)
                self.assertGreaterEqual(len(copied), 4)  # module, alias and both runtimes
                self.assertEqual(list(stage.glob(".nillib.stage.*")), [])
                if mask is not None:
                    for path in (destination_root, *destination_root.rglob("*")):
                        expected = (0o777 if path.is_dir() else 0o666) & ~mask
                        self.assertEqual(stat.S_IMODE(path.stat().st_mode), expected, path)

    def test_library_copy_failure_removes_partial_output_and_preserves_inputs(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-copy-failure-") as temporary:
            stage = Path(temporary) / "stage"
            nilstd = stage / "nilstd"
            nilstd.mkdir(parents=True)
            (nilstd / "answer.matrix").write_text(
                "book demo.answer\npublic answer returns override integer begin paragraph\ngive 42\nend paragraph\n",
                encoding="utf-8", newline="\n")
            originals = (OPTIONS.runtime, OPTIONS.shared_runtime)
            inputs = [stage / source.name for source in originals]
            for source, destination in zip(originals, inputs):
                shutil.copyfile(source, destination)
            expected = {path: PACKAGER.sha256(path) for path in inputs}
            original_copy = shutil.copyfile
            published = []

            def fail_second_copy(source, destination, *args, **kwargs):
                if Path(destination).is_relative_to(stage / "nillib"):
                    published.append(Path(destination))
                    if len(published) == 2:
                        raise OSError("injected publication copy failure")
                return original_copy(source, destination, *args, **kwargs)

            with mock.patch.object(PACKAGER.shutil, "copyfile", side_effect=fail_second_copy):
                with self.assertRaisesRegex(OSError, "injected publication copy failure"):
                    PACKAGER.compile_standard_library(OPTIONS.compiler, nilstd, stage, *inputs)
            self.assertEqual(len(published), 2)
            self.assertFalse((stage / "nillib").exists())
            self.assertEqual(list(stage.glob(".nillib.stage.*")), [])
            self.assertEqual({path: PACKAGER.sha256(path) for path in inputs}, expected)

    def test_library_install_preserves_existing_targets_and_rejects_links(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-copy-target-") as temporary:
            root = Path(temporary)
            private = root / "private"
            private.mkdir(mode=0o700)
            (private / "module.nil").write_bytes(b"completed output")
            nillib = root / "nillib"
            nillib.write_bytes(b"existing file")
            with self.assertRaisesRegex(SystemExit, "existing staged nillib"):
                PACKAGER.install_library_payload(private, nillib)
            self.assertEqual(nillib.read_bytes(), b"existing file")
            nillib.unlink()
            nillib.mkdir()
            (nillib / "keep").write_bytes(b"existing directory")
            with self.assertRaisesRegex(SystemExit, "existing staged nillib"):
                PACKAGER.install_library_payload(private, nillib)
            self.assertEqual((nillib / "keep").read_bytes(), b"existing directory")
            shutil.rmtree(nillib)
            if os.name != "nt":
                nillib.symlink_to(root / "absent", target_is_directory=True)
                with self.assertRaisesRegex(SystemExit, "existing staged nillib"):
                    PACKAGER.install_library_payload(private, nillib)
                self.assertTrue(nillib.is_symlink())
                self.assertEqual(nillib.readlink(), root / "absent")
                nillib.unlink()
                (private / "link.nil").symlink_to(private / "module.nil")
                with self.assertRaisesRegex(SystemExit, "must not contain symlinks"):
                    PACKAGER.install_library_payload(private, nillib)
                self.assertFalse(nillib.exists())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--native", action="store_true")
    OPTIONS = parser.parse_args()
    OPTIONS.compiler = OPTIONS.compiler.resolve(strict=True)
    OPTIONS.interpreter = OPTIONS.interpreter.resolve(strict=True)
    OPTIONS.runtime = OPTIONS.runtime.resolve(strict=True)
    candidates = [directory / name for directory in (OPTIONS.runtime.parent, OPTIONS.runtime.parent.parent / "bin")
                  for name in ("libnil.so", "libnil.dylib", "nil.dll") if (directory / name).is_file()]
    if len(candidates) != 1:
        raise SystemExit("mixed-source packaging test requires one shared runtime next to the static archive")
    OPTIONS.shared_runtime = candidates[0]
    unittest.main(argv=[sys.argv[0]], verbosity=2)
