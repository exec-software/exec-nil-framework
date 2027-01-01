#!/usr/bin/env python3
"""Bounded SDK evidence contracts; no Ny build or publication is performed."""

from __future__ import annotations

import json
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sdk_qualification as qualification


def fixture(revision="a" * 40):
    hashes = {name: "b" * 64 for name in qualification.TOOLS}
    return {
        "schema": "ny.sdk.v2",
        "source": {"revision": revision, "worktree_dirty": False},
        "host": {"system": "Linux", "machine": "x86_64"},
        "build": {"type": "Release", "llvm": "ON"},
        "tools": [{"name": name, "sha256": value} for name, value in hashes.items()],
        "native_runtime": {"sha256": "c" * 64},
        "qualification": {
            "mode": "rc-checks", "compiler_version": "nilcompiler 0.1.0",
            "native_backend_available": True,
            "evidence": {
                "source": {"revision": revision, "dirty": False, "fingerprint": "d" * 64},
                "build": {"type": "Release", "llvm_requested": "ON", "tests_requested": "ON", "cmake_version": "3.28.3",
                          "cxx_id": "GNU", "cxx_version": "13.3.0", "cxx_path": "/usr/bin/c++",
                          "llvm_version": "18.1.3", "system": "Linux", "machine": "x86_64",
                          "cross_compiling": False},
                "tests_enabled": True, "tools": hashes, "runtime_sha256": "c" * 64,
                "ctest": {"tests": 2, "passed": 2, "failed": 0, "errors": 0, "skipped": 0,
                          "report_sha256": "e" * 64, "registered_names_sha256": "f" * 64},
            },
        },
    }


def require_bash() -> str:
    """The thing under test is a POSIX shell script, so it needs a shell.

    Hosts without one cannot build the SDK at all, which is a property of the
    builder rather than something these cases can assert; say so instead of
    failing with a bare "file not found" from CreateProcess.
    """
    shell = shutil.which("bash")
    if shell is None:
        raise unittest.SkipTest("scripts/build-sdk.sh needs a POSIX shell; no bash on PATH")
    return shell


class QualificationTests(unittest.TestCase):
    def rejection(self, value, expected):
        errors = qualification.qualification_errors(value, True, "a" * 40)
        self.assertTrue(any(expected in error for error in errors), errors)

    def test_positive_metadata(self):
        self.assertEqual(qualification.qualification_errors(fixture(), True, "a" * 40), [])

    def test_new_tool_hashes_are_bound_and_historical_evidence_remains_valid(self):
        value = fixture()
        for name in ("nilcc", "nilprofile", "niltest", "aperture"):
            value["qualification"]["evidence"]["tools"][name] = "e" * 64
            self.rejection(value, "tool hashes differ")
            value["tools"] = [tool for tool in value["tools"] if tool["name"] != name]
            del value["qualification"]["evidence"]["tools"][name]
            self.assertEqual(qualification.qualification_errors(value, True, "a" * 40), [])

    def test_hivepick_evidence_requires_native_host_and_complete_inventory(self):
        value = fixture()
        value["tools"].append({"name": "hivepick", "sha256": "9" * 64})
        record = value["qualification"]
        evidence = record["evidence"]
        self.rejection(value, "tool hashes differ")
        evidence["tools"]["hivepick"] = "9" * 64
        self.assertEqual(qualification.qualification_errors(value, True), [])
        record["mode"] = "development"
        for machine in ("amd64", "AMD64", "x86_64"):
            evidence["build"]["machine"] = machine
            self.assertEqual(qualification.qualification_errors(value), [])
        for data, field, invalid in ((evidence["build"], "cross_compiling", True),
                                     (evidence["build"], "machine", "aarch64"),
                                     (evidence["build"], "llvm_requested", "OFF"),
                                     (value["host"], "machine", "aarch64"),
                                     (record, "native_backend_available", False)):
            with self.subTest(field=field):
                previous = data[field]
                data[field] = invalid
                self.assertTrue(any("hivepick" in error for error in qualification.qualification_errors(value)))
                data[field] = previous
        del evidence["tools"]["nilcc"]
        value["tools"] = [tool for tool in value["tools"] if tool["name"] != "nilcc"]
        self.rejection(value, "tool hashes differ")

    def test_nil_sdk_requires_matching_shared_runtime_evidence(self):
        value = fixture()
        value["schema"] = "nil.sdk.v1"
        value["native_shared_runtime"] = {"sha256": "1" * 64}
        value["qualification"]["capabilities"] = {}
        value["qualification"]["evidence"]["shared_runtime_sha256"] = "1" * 64
        with patch.object(qualification, "capability_errors", return_value=[]):
            self.assertEqual(qualification.qualification_errors(value, True), [])
            value["native_shared_runtime"]["sha256"] = "2" * 64
            self.rejection(value, "shared runtime hash differs")
            value["qualification"]["evidence"].pop("shared_runtime_sha256")
            self.rejection(value, "evidence fields are incomplete")

    def test_dirty_candidate(self):
        value = fixture()
        value["source"]["worktree_dirty"] = True
        value["qualification"]["evidence"]["source"]["dirty"] = True
        self.rejection(value, "clean source")

    def test_tests_skipped_candidate(self):
        value = fixture()
        value["qualification"]["evidence"].update(tests_enabled=False, ctest=None)
        self.rejection(value, "tests ON")

    def test_requested_llvm_is_not_actual_llvm(self):
        value = fixture()
        value["qualification"]["native_backend_available"] = False
        self.rejection(value, "actually available LLVM")
        self.rejection(value, "actual backend availability")

    def test_missing_detected_llvm_version(self):
        value = fixture()
        value["qualification"]["evidence"]["build"]["llvm_version"] = None
        self.rejection(value, "detected LLVM version")

    def test_final_revision_mismatch(self):
        self.rejection(fixture("b" * 40), "expected final revision")

    def test_snapshot_revision_mismatch(self):
        value = fixture()
        value["qualification"]["evidence"]["source"]["revision"] = "b" * 40
        self.rejection(value, "source identity differs")

    def test_artifact_changes_after_tests(self):
        value = fixture()
        value["tools"][0]["sha256"] = "e" * 64
        self.rejection(value, "tool hashes differ")
        value = fixture()
        value["native_runtime"]["sha256"] = "e" * 64
        self.rejection(value, "runtime hash differs")

    def test_configured_test_setting_must_match_evidence(self):
        value = fixture()
        value["qualification"]["evidence"]["build"]["tests_requested"] = "OFF"
        self.rejection(value, "configured CMake BUILD_TESTING")

    def test_failed_empty_and_all_skipped_ctest(self):
        for update in ({"passed": 1, "failed": 1},
                       {"tests": 0, "passed": 0},
                       {"passed": 0, "skipped": 2}):
            with self.subTest(update=update):
                value = fixture()
                value["qualification"]["evidence"]["ctest"].update(update)
                errors = qualification.qualification_errors(value, True, "a" * 40)
                self.assertTrue(any("CTest" in error for error in errors), errors)

    def test_any_skip_is_rejected_for_rc_but_recorded_for_development(self):
        value = fixture()
        value["qualification"]["evidence"]["ctest"].update(passed=1, skipped=1)
        self.rejection(value, "without failures/errors/skips")
        value["qualification"]["mode"] = "development"
        self.assertEqual(qualification.qualification_errors(value), [])

    def test_unsupported_host_and_cross_build(self):
        value = fixture()
        value["host"]["system"] = "Darwin"
        self.rejection(value, "Linux x86_64")
        value = fixture()
        value["qualification"]["evidence"]["build"]["cross_compiling"] = True
        self.rejection(value, "native Linux x86_64")

    def test_legacy_and_unqualified_development_remain_usable(self):
        value = fixture()
        value["schema"] = "ny.sdk.v1"
        value.pop("qualification")
        self.assertEqual(qualification.qualification_errors(value), [])
        self.rejection(value, "development-only")
        value = fixture()
        value["source"]["worktree_dirty"] = True
        value["qualification"].update(mode="development", evidence=None)
        self.assertEqual(qualification.qualification_errors(value), [])
        self.rejection(value, "development-only")

    def test_malformed_metadata_fails_without_traceback(self):
        for key in ("source", "build", "tools", "native_runtime", "qualification"):
            with self.subTest(key=key):
                value = fixture()
                value[key] = None
                self.assertTrue(qualification.qualification_errors(value, True, "a" * 40))

    def test_ctest_report_exact_set_and_freshness(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-evidence-test-") as temporary:
            report = Path(temporary) / "ctest.xml"
            report.write_text('<testsuite><testcase name="a"/><testcase name="b"><skipped/>'
                              '</testcase></testsuite>', encoding="utf-8", newline='\n')
            result = qualification.summarize_ctest(report, ["a", "b"], 0)
            self.assertEqual((result["tests"], result["passed"], result["skipped"]), (2, 1, 1))
            self.assertEqual(result["report_sha256"], qualification.digest(report))
            with self.assertRaisesRegex(ValueError, "registered tests"):
                qualification.summarize_ctest(report, ["a"], 0)
            with self.assertRaisesRegex(ValueError, "predates"):
                qualification.summarize_ctest(report, ["a", "b"], report.stat().st_mtime_ns + 1)
            report.write_text('<!DOCTYPE x [<!ENTITY a "a">]><testsuite/>', encoding="utf-8", newline='\n')
            with self.assertRaisesRegex(ValueError, "entity"):
                qualification.summarize_ctest(report, [], 0)

    def test_ctest_duplicate_names_are_rejected(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-report-duplicates-") as temporary:
            report = Path(temporary) / "ctest.xml"
            report.write_text('<testsuite><testcase name="a"/><testcase name="a"/></testsuite>',
                              encoding="utf-8", newline='\n')
            with self.assertRaisesRegex(ValueError, "registered tests"):
                qualification.summarize_ctest(report, ["a", "a"], 0)

    def test_cmake_value_preserves_quoted_path_characters(self):
        for value in ("C:/Program Files (x86)/Microsoft Visual Studio/cl.exe",
                      "C:/tool)chain;preview/cl.exe", " leading and trailing ", ""):
            with self.subTest(value=value):
                document = 'set(CMAKE_CXX_COMPILER "{}")\n'.format(value)
                self.assertEqual(qualification.cmake_value(document, "CMAKE_CXX_COMPILER"), value)

    def test_cmake_value_reads_unquoted_scalars_and_versions(self):
        for value in ("FALSE", "1", "18.1.8", "3.31.6-msvc6", "/usr/bin/c++"):
            with self.subTest(value=value):
                self.assertEqual(qualification.cmake_value(
                    'set(VALUE\t {} \t)\n'.format(value), "VALUE"), value)
                self.assertEqual(qualification.cmake_value(
                    'set(VALUE "{}")\n'.format(value), "VALUE"), value)

    def test_cmake_value_does_not_accept_partial_or_other_assignments(self):
        for document in ('set(VALUE "C:/Program Files (x86)/cl.exe)\n',
                         'set(VALUE "C:/broken\npath/cl.exe")\n',
                         'set(VALUE_EXTRA "not the requested value")\n',
                         'set(VALUE "unterminated"\n'):
            with self.subTest(document=document):
                self.assertEqual(qualification.cmake_value(document, "VALUE"), "")

    def configured_build(self, root, version="3.28.3", cache_version="3.28.3"):
        configured = root / "build/CMakeFiles" / version
        configured.mkdir(parents=True, exist_ok=True)
        llvm = root / "llvm"
        llvm.mkdir(exist_ok=True)
        (llvm / "LLVMConfig.cmake").write_text('set(LLVM_PACKAGE_VERSION "18.1.3")\n',
                                               encoding="utf-8", newline='\n')
        major, minor, patch_version = cache_version.split(".")
        (root / "build/CMakeCache.txt").write_text(
            "CMAKE_HOME_DIRECTORY:INTERNAL={}\nCMAKE_BUILD_TYPE:STRING=Release\n"
            "CMAKE_CACHE_MAJOR_VERSION:INTERNAL={}\nCMAKE_CACHE_MINOR_VERSION:INTERNAL={}\n"
            "CMAKE_CACHE_PATCH_VERSION:INTERNAL={}\nNIL_ENABLE_LLVM:BOOL=ON\n"
            "BUILD_TESTING:BOOL=ON\nLLVM_DIR:PATH={}\n".format(
                root, major, minor, patch_version, llvm), encoding="utf-8", newline='\n')
        (configured / "CMakeCXXCompiler.cmake").write_text(
            'set(CMAKE_CXX_COMPILER "/configured/c++")\nset(CMAKE_CXX_COMPILER_ID "GNU")\n'
            'set(CMAKE_CXX_COMPILER_VERSION "13.3.0")\n', encoding="utf-8", newline='\n')
        (configured / "CMakeSystem.cmake").write_text(
            'set(CMAKE_SYSTEM_NAME "Linux")\nset(CMAKE_SYSTEM_PROCESSOR "x86_64")\n'
            'set(CMAKE_CROSSCOMPILING "FALSE")\n', encoding="utf-8", newline='\n')
        return configured

    def test_hivepick_build_selection_ignores_stale_output_and_requires_selected_binary(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-tool-selection-") as temporary:
            root = Path(temporary)
            self.configured_build(root)
            build = root / "build"
            cache = build / "CMakeCache.txt"
            original = cache.read_text(encoding="utf-8")
            (build / "bin").mkdir()
            (build / "lib").mkdir()
            for name in qualification.HIVEPICK_TOOLS:
                (build / "bin" / qualification.executable(name)).write_bytes(name.encode())
            for name in ("libnil.a", "libnil.so"):
                (build / "lib" / name).write_bytes(name.encode())
            source = fixture()["qualification"]["evidence"]["source"]

            def snapshot(selection):
                cache.write_text(original + "NIL_BUILD_HIVEPICK:INTERNAL=" + selection + "\n",
                                 encoding="utf-8")
                return qualification.record_build(root, build, source["revision"], True)["tools"]

            with patch.object(qualification, "source_identity", return_value=source), \
                 patch.object(qualification, "command", return_value='{"tests":[{"name":"example"}]}'), \
                 patch.object(qualification, "record_capabilities", return_value={}):
                self.assertEqual(tuple(snapshot("OFF")), qualification.TOOLS)
                selected = snapshot("ON")
                self.assertEqual(tuple(selected), qualification.HIVEPICK_TOOLS)
                tool = build / "bin" / qualification.executable("hivepick")
                self.assertEqual(selected["hivepick"], qualification.digest(tool))
                tool.unlink()
                with self.assertRaises(FileNotFoundError):
                    snapshot("ON")
                with self.assertRaisesRegex(ValueError, "NIL_BUILD_HIVEPICK"):
                    snapshot("unknown")

    def test_build_configuration_reads_configured_versions_not_current_executables(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-config-evidence-") as temporary:
            root = Path(temporary)
            self.configured_build(root)
            with patch.object(qualification, "command", side_effect=AssertionError("must not probe PATH")):
                configuration = qualification.build_configuration(root, root / "build")
            self.assertEqual(configuration["cmake_version"], "3.28.3")
            self.assertEqual(configuration["cxx_path"], "/configured/c++")
            self.assertEqual(configuration["llvm_version"], "18.1.3")
            self.assertEqual(configuration["tests_requested"], "ON")
            self.assertFalse(configuration["cross_compiling"])
            with self.assertRaisesRegex(ValueError, "different source"):
                qualification.build_configuration(root / "other", root / "build")

    def test_build_configuration_accepts_configured_msvc_version_suffix(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-config-msvc-") as temporary:
            root = Path(temporary)
            self.configured_build(root, "3.31.6-msvc6", "3.31.6")
            # Stale metadata for another numeric version cannot supply evidence.
            self.configured_build(root, "3.31.60-msvc6", "3.31.6")
            with patch.object(qualification, "command", side_effect=AssertionError("must not probe PATH")):
                configuration = qualification.build_configuration(root, root / "build")
            self.assertEqual(configuration["cmake_version"], "3.31.6-msvc6")
            self.assertEqual(configuration["cxx_path"], "/configured/c++")
            value = fixture()
            value["qualification"]["evidence"]["build"].update(configuration)
            self.assertEqual(qualification.qualification_errors(value, True, "a" * 40), [])

    def test_build_configuration_preserves_full_windows_compiler_path(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-config-windows-path-") as temporary:
            root = Path(temporary)
            configured = self.configured_build(root, "3.31.6-msvc6", "3.31.6")
            compiler = ("C:/Program Files (x86)/Microsoft Visual Studio/2022/BuildTools/"
                        "VC/Tools/MSVC/14.44.35207/bin/Hostx64/x64/cl.exe")
            (configured / "CMakeCXXCompiler.cmake").write_text(
                'set(CMAKE_CXX_COMPILER "{}")\nset(CMAKE_CXX_COMPILER_ID "MSVC")\n'
                'set(CMAKE_CXX_COMPILER_VERSION "19.44.35229.0")\n'.format(compiler),
                encoding="utf-8", newline='\n')
            (configured / "CMakeSystem.cmake").write_text(
                'set(CMAKE_SYSTEM_NAME "Windows")\nset(CMAKE_SYSTEM_PROCESSOR "AMD64")\n'
                'set(CMAKE_CROSSCOMPILING FALSE)\n', encoding="utf-8", newline='\n')
            with patch.object(qualification, "command", side_effect=AssertionError("must not probe PATH")):
                configuration = qualification.build_configuration(root, root / "build")
            self.assertEqual(configuration["cxx_path"], compiler)
            self.assertEqual(configuration["cxx_id"], "MSVC")
            self.assertEqual(configuration["cxx_version"], "19.44.35229.0")
            self.assertEqual(configuration["cmake_version"], "3.31.6-msvc6")
            self.assertEqual(configuration["llvm_version"], "18.1.3")
            self.assertEqual(configuration["system"], "Windows")
            self.assertEqual(configuration["machine"], "AMD64")
            self.assertFalse(configuration["cross_compiling"])

    def test_build_configuration_rejects_wrong_base_and_invalid_suffix(self):
        for version in ("3.28.30", "3.28.30-msvc6", "3.29.3-msvc6", "3x28x3",
                        "3.28.3evil", "3.28.3-", "3.28.3--msvc6",
                        "3.28.3-msvc_6", "3.28.3-msvc..6", "3.28.3-msvc6 extra"):
            with self.subTest(version=version), \
                    tempfile.TemporaryDirectory(prefix="nil-sdk-config-wrong-") as temporary:
                root = Path(temporary)
                self.configured_build(root, version)
                with self.assertRaisesRegex(ValueError, "no configured CMake metadata"):
                    qualification.build_configuration(root, root / "build")

    def test_build_configuration_rejects_ambiguous_matching_versions(self):
        for versions in (("3.28.3", "3.28.3-msvc6"),
                         ("3.28.3-msvc5", "3.28.3-msvc6")):
            with self.subTest(versions=versions), \
                    tempfile.TemporaryDirectory(prefix="nil-sdk-config-ambiguous-") as temporary:
                root = Path(temporary)
                for version in versions:
                    self.configured_build(root, version)
                with self.assertRaisesRegex(ValueError, "ambiguous configured CMake"):
                    qualification.build_configuration(root, root / "build")
                # Do not resolve ambiguity by quietly ignoring incomplete metadata.
                (root / "build/CMakeFiles" / versions[0] / "CMakeSystem.cmake").unlink()
                with self.assertRaisesRegex(ValueError, "ambiguous configured CMake"):
                    qualification.build_configuration(root, root / "build")

    def test_build_configuration_requires_both_metadata_files(self):
        for metadata in ("CMakeCXXCompiler.cmake", "CMakeSystem.cmake"):
            with self.subTest(metadata=metadata), \
                    tempfile.TemporaryDirectory(prefix="nil-sdk-config-missing-") as temporary:
                root = Path(temporary)
                configured = self.configured_build(root, "3.28.3-msvc6")
                (configured / metadata).unlink()
                with self.assertRaisesRegex(ValueError, "configured CMake metadata is missing"):
                    qualification.build_configuration(root, root / "build")

    def test_build_record_rejects_configured_tests_mismatch(self):
        value = fixture()["qualification"]["evidence"]
        with tempfile.TemporaryDirectory(prefix="nil-sdk-test-setting-") as temporary, \
             patch.object(qualification, "source_identity", return_value=value["source"]):
            root = Path(temporary)
            self.configured_build(root)
            with self.assertRaisesRegex(ValueError, "BUILD_TESTING"):
                qualification.record_build(root, root / "build", "a" * 40, False)

    def test_collection_binds_source_tools_runtime_and_complete_report(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-collect-evidence-") as temporary:
            root = Path(temporary)
            stage = root / "stage"
            stage.mkdir()
            for name in qualification.TOOLS:
                (stage / qualification.executable(name)).write_text(name, encoding="utf-8", newline='\n')
            runtime = root / "libnil.a"
            runtime.write_bytes(b"fixture archive")
            shared = root / "libnil.so"
            shared.write_bytes(b"fixture shared runtime")
            report = root / "ctest.xml"
            report.write_text('<testsuite><testcase name="a"/><testcase name="b"/></testsuite>',
                              encoding="utf-8", newline='\n')
            value = fixture()["qualification"]["evidence"]
            snapshot = {"schema": "nil.sdk.build-evidence.v1", "recorded_ns": 0,
                        "source": value["source"], "build": value["build"],
                        "tests_enabled": True, "registered_tests": ["a", "b"],
                        "tools": {name: qualification.digest(stage / qualification.executable(name))
                                  for name in qualification.TOOLS},
                        "runtime_sha256": qualification.digest(runtime),
                        "shared_runtime_sha256": qualification.digest(shared)}
            evidence = root / "evidence.json"
            evidence.write_text(json.dumps(snapshot), encoding="utf-8", newline='\n')
            with patch.object(qualification, "source_identity", return_value=value["source"]) as identity, \
                 patch.object(qualification, "command", return_value="nilcompiler 0.1.0"), \
                 patch.object(qualification, "native_backend_available", return_value=True):
                def collect(evidence_path=evidence, report_path=report):
                    return qualification.collect_qualification(
                        root, stage, runtime, "a" * 40, "rc-checks", evidence_path, report_path, shared_runtime=shared)

                result = collect()
                self.assertEqual(result["evidence"]["ctest"]["passed"], 2)
                self.assertEqual(result["evidence"]["tools"], snapshot["tools"])
                native = stage / qualification.executable("hivepick")
                native.write_bytes(b"native executable")
                with self.assertRaisesRegex(ValueError, "tools/runtime differ"):
                    collect()
                snapshot["tools"]["hivepick"] = qualification.digest(native)
                evidence.write_text(json.dumps(snapshot), encoding="utf-8")
                self.assertEqual(collect()["evidence"]["tools"], snapshot["tools"])
                native.unlink()
                with self.assertRaisesRegex(ValueError, "tools/runtime differ"):
                    collect()
                del snapshot["tools"]["hivepick"]
                evidence.write_text(json.dumps(snapshot), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "requires its CTest"):
                    collect(report_path=None)
                with self.assertRaisesRegex(ValueError, "pre-test build evidence"):
                    collect(evidence_path=None)
                identity.return_value = dict(value["source"], fingerprint="e" * 64)
                with self.assertRaisesRegex(ValueError, "source identity changed"):
                    collect()
                identity.return_value = value["source"]
                original_shared = shared.read_bytes()
                shared.write_bytes(b"changed shared runtime")
                with self.assertRaisesRegex(ValueError, "shared runtime differs"):
                    collect()
                shared.write_bytes(original_shared)
                original_runtime = runtime.read_bytes()
                runtime.write_bytes(b"changed archive")
                with self.assertRaisesRegex(ValueError, "tools/runtime differ"):
                    collect()
                runtime.write_bytes(original_runtime)
                (stage / qualification.executable("nilcompiler")).write_bytes(b"changed compiler")
                with self.assertRaisesRegex(ValueError, "tools/runtime differ"):
                    collect()

    def test_backend_probe_requires_successful_nonempty_object(self):
        for status, diagnostic, output in ((0, "", b"object"),
                                           (1, "this Ny build has no LLVM backend", None),
                                           (0, "", None), (0, "", b""),
                                           (1, "unexpected failure", None),
                                           (1, "this Ny build has no LLVM backend", b"partial")):
            with self.subTest(status=status, diagnostic=diagnostic, output=output):
                def run(arguments, **kwargs):
                    if output is not None:
                        Path(arguments[2]).write_bytes(output)
                    return subprocess.CompletedProcess(arguments, status, stdout="", stderr=diagnostic)

                with patch.object(qualification.subprocess, "run", side_effect=run):
                    if status == 0 and output:
                        self.assertTrue(qualification.native_backend_available(Path("/unused/nilassembler")))
                    elif status > 0 and "no LLVM backend" in diagnostic and output is None:
                        self.assertFalse(qualification.native_backend_available(Path("/unused/nilassembler")))
                    else:
                        with self.assertRaisesRegex(ValueError, "capability probe failed"):
                            qualification.native_backend_available(Path("/unused/nilassembler"))

    def test_real_clean_git_identity_and_subsequent_edit(self):
        with tempfile.TemporaryDirectory(prefix="nil-sdk-clean-source-") as temporary:
            root = Path(temporary)
            source = root / "source.ny"
            source.write_text("fn main() -> i32\nreturn 0\nend fn\n", encoding="utf-8", newline='\n')
            subprocess.run(["git", "init", "--quiet", str(root)], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            subprocess.run(["git", "add", "source.ny"], cwd=root, check=True)
            subprocess.run(["git", "-c", "user.name=NIL Framework SDK Tests", "-c", "user.email=sdk@example.invalid",
                            "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                            "commit", "--quiet", "-m", "qualification fixture"], cwd=root, check=True)
            identity = qualification.source_identity(root)
            self.assertFalse(identity["dirty"])
            value = fixture(identity["revision"])
            value["qualification"]["evidence"]["source"] = identity
            self.assertEqual(qualification.qualification_errors(value, True, identity["revision"]), [])
            source.write_text("changed\n", encoding="utf-8", newline='\n')
            changed = qualification.source_identity(root)
            self.assertTrue(changed["dirty"])
            self.assertNotEqual(changed["fingerprint"], identity["fingerprint"])

    def test_builder_rejects_invalid_rc_settings_before_build(self):
        for setting in ({"NIL_RUN_TESTS": "OFF"}, {"NIL_ENABLE_LLVM": "OFF"},
                        {"NIL_ALLOW_DIRTY_SOURCE": "ON"}, {"NIL_BUILD_TYPE": "Debug"}):
            environment = os.environ.copy()
            environment.update(NIL_SDK_QUALIFICATION="rc-checks", NIL_RUN_TESTS="ON",
                               NIL_ENABLE_LLVM="ON", NIL_ALLOW_DIRTY_SOURCE="OFF",
                               NIL_BUILD_TYPE="Release", NIL_BUILD_EXPERIMENTAL_TOOLS="ON",
                               NIL_BUILD_DIR=str(ROOT / "build"))
            environment.update(setting)
            result = subprocess.run([require_bash(), str(ROOT / "scripts/build-sdk.sh")], env=environment,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("RC SDK checks require", result.stderr)

    def test_builder_canonical_environment_wins_over_legacy_alias(self):
        environment = {key: value for key, value in os.environ.items() if not key.startswith(("NY_", "NIL_"))}
        environment.update(NIL_SDK_QUALIFICATION="invalid", NY_SDK_QUALIFICATION="development")
        result = subprocess.run([require_bash(), str(ROOT / "scripts/build-sdk.sh")], env=environment,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn("NIL_SDK_QUALIFICATION must", result.stderr)
        environment.pop("NIL_SDK_QUALIFICATION")
        environment["NY_SDK_QUALIFICATION"] = "invalid"
        result = subprocess.run([require_bash(), str(ROOT / "scripts/build-sdk.sh")], env=environment,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn("NIL_SDK_QUALIFICATION must", result.stderr)

    def test_explicit_validator_rc_mode_cannot_skip_execution_or_revision(self):
        for arguments, diagnostic in ((["--skip-smoke", "--expected-revision", "a" * 40], "cannot skip"),
                                      ([], "requires --expected-revision")):
            result = subprocess.run([sys.executable, str(ROOT / "scripts/validate-sdk.py"),
                                     "--require-rc-checks", *arguments, "/nonexistent-sdk-fixture"],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertIn(diagnostic, result.stderr)

    def test_expected_revision_rejects_non_git_object_lengths(self):
        result = subprocess.run([sys.executable, str(ROOT / "scripts/validate-sdk.py"),
                                 "--expected-revision", "a" * 41, "/nonexistent-sdk-fixture"],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn("full lowercase Git revision", result.stderr)


class RuntimeLayoutTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("nil_package_layout_test", ROOT / "scripts/package-sdk.py")
        self.package = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.package)
        self.temporary = tempfile.TemporaryDirectory(prefix="nil-sdk-runtime-layout-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for name in ("nilstd", "docs"):
            (self.root / name).mkdir()
        for name in (*self.package.REQUIRED_TOOLS, "LICENSE"):
            path = self.root / (name if name == "LICENSE" else self.package.executable_name(name))
            path.write_text("fixture", newline='\n')
            path.chmod(0o755)
        from sdk_native_archive_validation import sysv_archive
        self.static = self.root / "libnil.a"
        self.static.write_bytes(sysv_archive())
        self.shared = self.root / "libnil.so"
        header = bytearray(120)
        header[:7] = b"\x7fELF\x02\x01\x01"
        header[16:18] = (3).to_bytes(2, "little")
        header[32:40] = (64).to_bytes(8, "little")
        header[54:56] = (56).to_bytes(2, "little")
        header[56:58] = (1).to_bytes(2, "little")
        self.shared.write_bytes(header)
        # A staged SDK carries the freestanding runtime beside the hosted pair.
        # A consumer with no C library links this one and nothing else.
        self.freestanding = self.root / "libnilruntime_freestanding.a"
        self.freestanding.write_bytes(sysv_archive())

    def test_installed_notices_share_one_sdk_license(self):
        notices = ROOT / "nilcompiler" / "third_party"
        mit = (ROOT / "LICENSE").read_text(encoding="utf-8")
        unicode = (notices / "unicode/LICENSE").read_text(encoding="utf-8")
        qr = (notices / "qrcodegen/LICENSE").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory(prefix="nil-sdk-notices-") as temporary:
            project = Path(temporary)
            (project / "CMakeLists.txt").write_text(
                'cmake_minimum_required(VERSION 3.20)\nproject(SdkNotices NONE)\n'
                'include("${NIL_SOURCE_ROOT}/cmake/NilSdkLicense.cmake")\n'
                'nil_install_sdk_license()\n', encoding="utf-8")
            build = project / "build"
            for enabled in ("OFF", "ON"):
                with self.subTest(qr=enabled):
                    (self.root / "LICENSE").unlink()
                    subprocess.run(["cmake", "-S", project, "-B", build, f"-DNIL_SOURCE_ROOT={ROOT.as_posix()}",
                                    f"-DNIL_ENABLE_QR_PNG={enabled}"], check=True, capture_output=True, timeout=10)
                    subprocess.run(["cmake", "--install", build, "--prefix", self.root],
                                   check=True, capture_output=True, timeout=10)
                    license_text = (self.root / "LICENSE").read_text(encoding="utf-8")
                    self.assertTrue(license_text.startswith(mit))
                    self.assertEqual(license_text.count(unicode), 1)
                    self.assertEqual(license_text.count(qr), int(enabled == "ON"))
                    self.package.validate_stage_input(self.root)

    def test_both_runtime_forms_required_and_returned(self):
        self.assertEqual(self.package.validate_stage_input(self.root),
                         (self.static, self.shared, self.freestanding))
        self.shared.unlink()
        with self.assertRaisesRegex(SystemExit, "matching shared native runtime"):
            self.package.validate_stage_input(self.root)

    def test_freestanding_runtime_is_required_and_must_be_an_archive(self):
        self.freestanding.unlink()
        with self.assertRaisesRegex(SystemExit, "freestanding runtime archive"):
            self.package.validate_stage_input(self.root)
        self.freestanding.write_bytes(b"not an archive")
        with self.assertRaisesRegex(SystemExit, "freestanding runtime fails supported archive framing"):
            self.package.validate_stage_input(self.root)

    def test_new_packages_require_every_executable(self):
        for name in self.package.REQUIRED_TOOLS:
            with self.subTest(name=name):
                path = self.root / self.package.executable_name(name)
                path.unlink()
                with self.assertRaisesRegex(SystemExit, "missing files=.*" + name):
                    self.package.validate_stage_input(self.root)
                path.write_text("fixture", newline='\n')
                if os.name != "nt":
                    path.chmod(0o644)
                    with self.assertRaisesRegex(SystemExit, "tool is not executable.*" + name):
                        self.package.validate_stage_input(self.root)
                    path.chmod(0o755)

    def test_hivepick_stage_requires_baseline_and_executable_mode(self):
        tool = self.root / self.package.executable_name("hivepick")
        tool.write_bytes(b"native")
        if os.name != "nt":
            tool.chmod(0o644)
            with self.assertRaisesRegex(SystemExit, "tool is not executable.*hivepick"):
                self.package.validate_stage_input(self.root)
        tool.chmod(0o755)
        self.package.validate_stage_input(self.root)
        (self.root / self.package.executable_name("nilcc")).unlink()
        with self.assertRaisesRegex(SystemExit, "missing files=.*nilcc"):
            self.package.validate_stage_input(self.root)

    def test_sealed_tool_inventory_accepts_historical_tools_and_rejects_mismatch(self):
        spec = importlib.util.spec_from_file_location("nil_validator_inventory_test", ROOT / "scripts/validate-sdk.py")
        validator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(validator)
        native = self.root / "nillib/native"
        native.mkdir(parents=True)
        self.static.rename(native / self.static.name)
        self.shared.rename(native / self.shared.name)
        self.freestanding.rename(native / self.freestanding.name)
        (self.root / "manifest.json").write_text("{}", newline='\n')

        def records(names):
            return [{"name": name, "path": validator.executable_name(name),
                     "bytes": (self.root / validator.executable_name(name)).stat().st_size,
                     "sha256": validator.sha256(self.root / validator.executable_name(name))}
                    for name in names]

        from hive_sdk import HIVE_ARCHIVE, write_hive_zip
        archive = self.root / HIVE_ARCHIVE
        write_hive_zip(ROOT, archive)
        native = self.root / validator.executable_name("hivepick")
        native.write_bytes(b"fixture")
        native.chmod(0o755)
        inventories = (validator.HIVEPICK_TOOLS, validator.REQUIRED_TOOLS, validator.NILPROFILE_TOOLS,
                       validator.NILTEST_TOOLS, validator.APERTURE_TOOLS, validator.LEGACY_TOOLS)
        previous = None
        for supported in inventories:
            with self.subTest(tools=supported):
                self.assertEqual(validator.inventory_tools(validator.executable_name(n) for n in supported),
                                 supported)
                current = records(supported)
                errors = validator.root_layout_errors(self.root)
                files, directories = validator.inventory_tree(self.root, errors)
                validator.validate_exact_layout(self.root, files, directories, errors)
                validator.validate_tools(current, files, errors)
                self.assertEqual(errors, [])
                if previous:
                    validator.validate_tools(previous, files, errors)
                    missing = previous[-1]["path"]
                    self.assertTrue(any("missing file: " + missing in error for error in errors), errors)
                errors = []
                validator.validate_tools(current[:-1], files, errors)
                self.assertTrue(any("canonical ordered tool set" in error for error in errors), errors)
                if supported == validator.LEGACY_TOOLS:
                    break
                last = current[-1]["path"]
                tool = self.root / last
                tool.write_text("changed payload", newline='\n')
                errors = []
                validator.validate_tools(current, files, errors)
                self.assertTrue(any(last + " hash mismatch" in error for error in errors), errors)
                tool.unlink()
                if supported == validator.NILPROFILE_TOOLS:
                    archive.unlink()
                previous = current
        (self.root / "unexpected-tool").write_text("fixture", newline='\n')
        self.assertTrue(validator.root_layout_errors(self.root))
        self.assertIn("9 tools", validator.validation_success_message(False, 1, 1, 9))

    def test_aperture_identity_keeps_its_preview_version(self):
        spec = importlib.util.spec_from_file_location("nil_validator_identity_test", ROOT / "scripts/validate-sdk.py")
        validator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(validator)
        outputs = [subprocess.CompletedProcess([], 0, "Usage: aperture <command>\n", ""),
                   subprocess.CompletedProcess([], 0, "aperture 0.1.0-dev (NIL Framework)\n", "")]
        with patch.object(validator.subprocess, "run", side_effect=outputs):
            self.assertIsNone(validator.tool_identity_error(
                self.root / "aperture", "aperture", "Usage: aperture", self.root, {},
                version_suffix=" (NIL Framework)"))
        outputs[-1] = subprocess.CompletedProcess([], 0, "nilcompiler 1.0.0\n", "")
        with patch.object(validator.subprocess, "run", side_effect=outputs):
            self.assertIn("version identity failed", validator.tool_identity_error(
                self.root / "aperture", "aperture", "Usage: aperture", self.root, {},
                version_suffix=" (NIL Framework)"))

    def test_duplicate_or_malformed_shared_runtime_rejected(self):
        (self.root / "libnil.dylib").write_bytes(self.shared.read_bytes())
        with self.assertRaisesRegex(SystemExit, "matching shared native runtime"):
            self.package.validate_stage_input(self.root)
        (self.root / "libnil.dylib").unlink()
        self.shared.write_bytes(b"not a shared library")
        with self.assertRaisesRegex(SystemExit, "invalid library framing"):
            self.package.validate_stage_input(self.root)

    def test_windows_pair_accepts_mingw_and_msvc_static_names(self):
        self.shared.unlink()
        self.shared = self.root / "nil.dll"
        header = bytearray(512)
        header[:2] = b"MZ"
        header[60:64] = (128).to_bytes(4, "little")
        header[128:132] = b"PE\0\0"
        header[134:136] = (1).to_bytes(2, "little")  # One section.
        header[148:150] = (240).to_bytes(2, "little")
        header[150:152] = (0x2000).to_bytes(2, "little")  # IMAGE_FILE_DLL.
        header[152:154] = (0x20b).to_bytes(2, "little")  # PE32+.
        self.shared.write_bytes(header)
        self.assertEqual(self.package.validate_stage_input(self.root),
                         (self.static, self.shared, self.freestanding))
        msvc_static = self.static.rename(self.root / "nil.lib")
        self.assertEqual(self.package.validate_stage_input(self.root),
                         (msvc_static, self.shared, self.freestanding))
        self.static.write_bytes(msvc_static.read_bytes())
        with self.assertRaisesRegex(SystemExit, "exactly one native runtime archive"):
            self.package.validate_stage_input(self.root)

    def test_platform_pair_mismatch_rejected(self):
        self.static.rename(self.root / "nil.lib")
        with self.assertRaisesRegex(SystemExit, "matching shared native runtime"):
            self.package.validate_stage_input(self.root)

    def test_validator_existing_stage_fails_cleanly_before_inventory(self):
        result = subprocess.run([sys.executable, str(ROOT / "scripts/validate-sdk.py"),
                                 str(self.root), "--skip-smoke"], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("SDK validation failed", result.stdout)

    def test_new_manifest_requires_shared_record(self):
        spec = importlib.util.spec_from_file_location("nil_validate_layout_test", ROOT / "scripts/validate-sdk.py")
        validator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(validator)
        path = "nillib/native/libnil.so"
        record = {"path": path, "bytes": self.shared.stat().st_size, "sha256": qualification.digest(self.shared)}
        errors = []
        validator.validate_shared_runtime(record, {path: self.shared}, errors)
        self.assertEqual(errors, [])
        record["sha256"] = "0" * 64
        validator.validate_shared_runtime(record, {path: self.shared}, errors)
        self.assertTrue(any("hash mismatch" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
