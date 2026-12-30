#!/usr/bin/env python3
"""Check scratchpad entry graphs, scope recovery and generator locations."""

import argparse
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import (Source, TraceError, branch, current, fn, link, module, ret,
                  scratchpad, show, state, trace_origins, unit)


class Scratchpads(unittest.TestCase):
    def tearDown(self):
        with self.assertRaises(RuntimeError):
            current()

    def test_same_bytes_as_explicit_entry(self):
        with scratchpad() as empty:
            pass
        self.assertEqual(bytes(empty), unit(fn(lambda: 0, name="main")))

        count = state("count", "i32", 20)

        @fn(defer=True)
        def add(n):
            return n + count.v

        declarations = module("demo"), link("utilities"), count, add
        for shared in (False, True):
            with self.subTest(share_literals=shared):
                with scratchpad(*declarations, share_literals=shared) as pad:
                    count.v = count.v + 1
                    show(add(20) + 1)

                @fn(share_literals=shared)
                def main() -> int:
                    count.v = count.v + 1
                    show(add(20) + 1)
                    return 0

                self.assertEqual(bytes(pad), unit(*declarations, main))

    def test_explicit_and_conditional_returns(self):
        with scratchpad() as direct:
            ret(9)
        self.assertEqual(bytes(direct), unit(fn(lambda: 9, name="main")))

        with scratchpad() as partial:
            branch(False, lambda: ret(1))

        @fn
        def main() -> int:
            branch(False, lambda: ret(1))
            return 0

        self.assertEqual(bytes(partial), unit(main))

        with scratchpad() as complete:
            branch(True, lambda: ret(2), lambda: ret(3))

        @fn(name="main")
        def both() -> int:
            branch(True, lambda: ret(2), lambda: ret(3))

        self.assertEqual(bytes(complete), unit(both))
        with self.assertRaisesRegex(TypeError, "i32"):
            with scratchpad():
                branch(False, lambda: ret())

    def test_entry_contract(self):
        with self.assertRaises(TypeError):
            scratchpad(share_literals=1)
        for deferred in (False, True):
            with self.assertRaisesRegex(ValueError, "main"):
                scratchpad(fn(lambda: 0, name="main", defer=deferred))
        with self.assertRaises(TypeError):
            with scratchpad(object()):
                show(1)

    def test_retry_and_sealing(self):
        pad = scratchpad()
        with self.assertRaises(RuntimeError):
            bytes(pad)
        with self.assertRaises(LookupError):
            with pad:
                old = current()(42)
                show(old)
                raise LookupError("abandon this draft")
        with self.assertRaises(RuntimeError):
            bytes(pad)
        with self.assertRaises(TypeError):
            with pad:
                ret()
        with pad as active:
            self.assertIs(active, pad)
            with self.assertRaises(RuntimeError):
                bytes(pad)
            with self.assertRaises(RuntimeError):
                with pad:
                    pass
            with self.assertRaises(ValueError):
                show(old)
            ret(5)
        sealed = bytes(pad)
        self.assertEqual(sealed, unit(fn(lambda: 5, name="main")))
        with self.assertRaises(RuntimeError):
            with pad:
                pass
        self.assertEqual(bytes(pad), sealed)

    def test_nested_scopes(self):
        with scratchpad() as outer:
            graph = current()
            a = graph(7)
            with scratchpad() as inner:
                b = current()(9)
                with self.assertRaises(ValueError):
                    show(a)
                ret(b)
            self.assertIs(current(), graph)
            with self.assertRaises(ValueError):
                show(b)
            with self.assertRaises(TypeError):
                with scratchpad():
                    ret()
            self.assertIs(current(), graph)
            ret(a)
        self.assertEqual(bytes(outer), unit(fn(lambda: 7, name="main")))
        self.assertEqual(bytes(inner), unit(fn(lambda: 9, name="main")))

    def test_origins_after_failed_deferred_helper(self):
        # Two identical entries traced on different lines would be ambiguous.
        # The failed draft must leave no entry in the origin collector.
        with trace_origins(root=Path(__file__).resolve().parent) as trace:
            @fn(defer=True)
            def helper() -> int:
                return later()

            pad = scratchpad(helper)
            with self.assertRaises(TraceError):
                with pad:
                    show(helper())
            with self.assertRaises(RuntimeError):
                bytes(pad)

            def later():
                return 42

            with pad:
                line = sys._getframe().f_lineno + 1
                show(helper())

        with tempfile.TemporaryDirectory(prefix="hive scratchpad ") as folder:
            path = Path(folder) / "demo.hvb"
            path.write_bytes(bytes(pad))
            source = Source(path, assembler=ASSEMBLER)
            origins = trace.bind(source)
        self.assertEqual(source.parameters("main"), ())
        self.assertEqual(source.functions(), [("helper", 2), ("main", 4)])
        self.assertEqual([row["name"] for row in source.nodes("main")],
                         ["g_call", "g_print", "g_int", "g_ret"])
        for key in (1, 2):
            entry = origins.locate("main", key)
            self.assertEqual((entry["path"], entry["line"]), (Path(__file__).name, line))
        for key in (3, 4):  # Synthesized zero and return have no host statement.
            self.assertIsNone(origins.locate("main", key))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--assembler", required=True, type=Path)
    ASSEMBLER = parser.parse_args().assembler.resolve()
    unittest.main(argv=[sys.argv[0]])
