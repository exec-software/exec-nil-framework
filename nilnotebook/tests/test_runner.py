"""Runner contracts. Set NIL_SDK to run the real Ny, Matrix and NIL cases."""

import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from nilnotebook.runner import CellError, Runner, _execute


class RunnerTests(unittest.TestCase):
    def test_argument_validation(self):
        for timeout in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                Runner(timeout=timeout)
        runner = Runner()
        with self.assertRaises(CellError):
            runner.run("python", "print(42)")
        for options in (dict(define=""), dict(define="x", program=True),
                        dict(define="x", args=["a"])):
            with self.assertRaises(CellError):
                runner.run("ny", "let x = 1", **options)
        with self.assertRaises(CellError):
            runner.run("nil", "module root", define="code")
        with self.assertRaises(CellError):
            runner.run("matrix", "say 42", args=["a\0b"])

    def test_explicit_sdk_takes_precedence_over_env_and_path(self):
        with tempfile.TemporaryDirectory() as missing:
            runner = Runner(Path(missing))
            with self.assertRaisesRegex(CellError, "nilcompiler"):
                runner.run("ny", "println(42)")
            with self.assertRaisesRegex(CellError, "nilinterpreter"):
                runner.run("nil", "module root")

    def test_discovery_without_sdk(self):
        with mock.patch.dict(os.environ, {"NIL_SDK": "", "PATH": ""}):
            with self.assertRaisesRegex(CellError, "NIL_SDK"):
                Runner().run("ny", "println(42)")

    def test_diagnostics_are_separate_from_captured_output(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            out = _execute([sys.executable, "-c", "import sys; print(1); print('warn', file=sys.stderr)"],
                           Path.cwd(), time.monotonic() + 5)
            self.assertEqual(out, "1\n")
            self.assertEqual(stderr.getvalue(), "warn\n")

    def test_bounded_output_on_both_streams(self):
        for stream in ("stdout", "stderr"):
            with self.subTest(stream=stream), self.assertRaisesRegex(CellError, "output limit"):
                _execute([sys.executable, "-c", f"import sys; sys.{stream}.write('x' * 2000000)"],
                         Path.cwd(), time.monotonic() + 5)

    def assert_reaped(self, expected, timeout=5):
        children = []
        popen = subprocess.Popen

        def track(*args, **kwargs):
            children.append(popen(*args, **kwargs))
            return children[-1]

        with mock.patch("nilnotebook.runner.subprocess.Popen", side_effect=track):
            with self.assertRaises(expected):
                _execute([sys.executable, "-c", "import time; time.sleep(30)"], Path.cwd(),
                         time.monotonic() + timeout)
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].returncode)

    def test_timeout_reaps_the_child(self):
        self.assert_reaped(CellError, timeout=0.3)

    def test_interrupt_reaps_the_child_and_propagates(self):
        # Inject at the first deadline check after launch without signalling
        # the test runner's process group or touching global clocks.
        with mock.patch("nilnotebook.runner.time") as clock:
            clock.monotonic.side_effect = [time.monotonic(), KeyboardInterrupt]
            self.assert_reaped(KeyboardInterrupt)


@unittest.skipUnless(os.environ.get("NIL_SDK") or shutil.which("nilcompiler"),
                     "set NIL_SDK or put the SDK tools on PATH")
class SDKTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="nil notebook ")
        self.addCleanup(directory.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(directory.name)
        self.runner = Runner()

    def test_both_languages_and_loose_nil(self):
        self.assertEqual(self.runner.run("ny", "println(6 * 7)"), "42\n")
        self.assertEqual(self.runner.run("matrix", "say 6 times 7"), "42\n")
        self.assertEqual(self.runner.run("nil", """module root
function main -> i32:
    PUSH_CONST 42
    CALL println 1
    PUSH_CONST 0
    RET
end function
"""), "42\n")
        self.assertEqual(list(Path.cwd().iterdir()), [])

    def test_definition_lifetime_and_no_statement_replay(self):
        run = self.runner.run
        ny = "fn answer() -> i32\n    return 42\nend fn"
        matrix = "answer returns number begin paragraph\n    give 13\nend paragraph"
        self.assertEqual(run("ny", ny, define="helper"), "")
        self.assertEqual(run("matrix", matrix, define="helper"), "")
        self.assertEqual(run("ny", 'println("first")\nprintln(answer())'), "first\n42\n")
        self.assertEqual(run("matrix", "say answer with nothing"), "13\n")
        self.assertEqual(run("ny", ny.replace("42", "7"), define="helper"), "")
        with self.assertRaisesRegex(CellError, "missing"):
            run("ny", ny.replace("42", "missing"), define="helper")
        with self.assertRaisesRegex(CellError, "declarations"):
            run("ny", 'println("side effect")', define="helper")
        with self.assertRaisesRegex(CellError, "Duplicate"):
            run("ny", "fn main() -> i32\nreturn 0\nend fn", define="helper")
        self.assertEqual(run("ny", "println(answer())"), "7\n")
        self.assertEqual(run("matrix", "say answer with nothing"), "13\n")
        self.runner.reset()
        for language, source in [("ny", "println(answer())"), ("matrix", "say answer with nothing")]:
            with self.assertRaisesRegex(CellError, "answer"):
                run(language, source)

    def test_whole_program_is_independent_and_arguments_are_literal(self):
        run = self.runner.run
        run("ny", "fn answer() -> i32\nreturn 0\nend fn", define="helper")
        program = """module app
import nil.std.system.std_sys
fn answer() -> i32
    return 23
end fn
fn main() -> i32
    println(answer())
    println(nil::std::system::arg_count())
    println(nil::std::system::arg(0))
    return 0
end fn
"""
        self.assertEqual(run("ny", program, program=True, args=["--one two & three"]),
                         "23\n1\n--one two & three\n")
        self.assertEqual(run("ny", "println(answer())"), "0\n")

    def test_notebook_relative_import(self):
        Path("helper.ny").write_text("module helper\npub fn twice(x: i32) -> i32\n"
                                     "return x * 2\nend fn\n", encoding="utf-8")
        self.runner.run("ny", "import helper", define="imports")
        self.assertEqual(self.runner.run("ny", "println(helper::twice(21))"), "42\n")

    def test_runtime_failure_is_reported_and_strict(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("NIL_CRASH_DIR", None)
            os.environ.pop("NIL_CRASH_REPORT", None)
            with self.assertRaisesRegex(CellError, "out of bounds"):
                self.runner.run("ny", "let values: array<i32> = [3]\nprintln(values[4])")
            self.assertEqual(list(Path.cwd().iterdir()), [])
        with self.assertRaisesRegex(CellError, "status 7"):
            self.runner.run("ny", "return 7")
        self.assertEqual(self.runner.run("ny", "println(1)"), "1\n")
