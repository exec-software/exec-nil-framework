#!/usr/bin/env python3
"""Follow saved output ranges back to recorded visits with only the packaged SDK."""

from base64 import b64encode
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from hive import Graph, module
from hive.archive import DataArchive, pack_chunks
from hive.causes import topology
from hive.provenance import Provenance
from hive.views import AssetView
from hive.visits import validate_visits
from hive_sdk import write_hive_zip


def fixture():
    """Two calls advance a byte cursor by two. No VM is needed to save the evidence."""
    advance = Graph("advance", ["cursor"])
    end = advance.args[0] + 2
    advance.ret(end)
    main = Graph()
    first = main.call("advance", 1)
    second = main.call("advance", first)
    main.ret(second)
    source = module("emit") + bytes(advance) + bytes(main)
    callers = [dict(site=dict(file="emit.hvb", function="main", id=call.id), inputs=[])
               for call in (first, second)]
    target = dict(file="emit.hvb", function="advance", id=end.id)
    shape = dict(nodes=[[end.id, "binary"], [1, "param"], [2, "int"]],
                 edges=[[1, end.id, 0], [2, end.id, 1]], root=end.id, line=1,
                 function="advance", direction="up", truncated=False)
    # Independent canonical JSON fingerprints of the cursor values 1 and 3.
    column = b64encode(sha256(b"1").digest() + sha256(b"3").digest()).decode("ascii")
    row = dict(probe_count=2, columns={"1": column}, state={}, instructions=9,
               exit_code=0, stdout=sha256(b"").hexdigest(), callers="AAEAAg==")
    ref = dict(schema="nil.visits.v2", generation=7, target=target, frames=[row],
               topology=topology(shape), caller_table=callers,
               graph=sha256(json.dumps(shape, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
    validate_visits(ref)
    return source, ref


class OfflineProvenance(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="offline provenance ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.capture = self.root / "trace.hva"
        self.source, self.ref = fixture()
        self.book = Provenance()
        self.book.visits("run", self.ref, source=self.source)
        self.inputs = ExitStack()
        self.addCleanup(self.inputs.close)
        self.folder = Path(self.inputs.enter_context(TemporaryDirectory(dir=self.root)))
        self.asset("raw", "~éXY.".encode())
        self.asset("copy", b"[_]")
        self.asset("out", b"!")

    def asset(self, name, data):
        path = self.folder / name
        pin = pack_chunks([data], path, size=len(data))["root_sha256"]
        archive = self.inputs.enter_context(DataArchive.open(path, expected=pin))
        self.book.asset(name, AssetView(archive))

    def save(self):
        # Register writes out of order. The first and last bytes have no observed writer.
        self.book.record("raw", 3, 2, visits="run", frame=1, hit=2, values={"1": 3})
        self.book.record("raw", 1, 2, visits="run", frame=1, hit=1, values={"1": 1}, following={"1": 3})
        self.book.derive("copy", 1, 1, source="raw", source_offset=1, source_length=2)
        self.book.derive("out", 0, 1, source="copy", source_offset=1, source_length=1)
        root = self.book.save(self.capture)["root_sha256"]
        self.inputs.close()  # Delete every original asset before the first query.
        return root

    def test_writers_and_gaps(self):
        pin = self.save()
        with Provenance.open(self.capture, expected=pin) as book:
            raw = book.view("raw")
            selected = raw.text(0, 1)
            self.assertEqual(selected.value, "é")
            info = book.trace("raw", selected)
            self.assertEqual(info["status"], "complete")
            writer = info["spans"][0]["writer"]
            for key in ("target", "generation", "graph"):
                self.assertEqual(writer[key], self.ref[key])
            self.assertEqual(writer["source_sha256"], sha256(self.source).hexdigest())
            self.assertEqual((writer["frame"], writer["hit"]), (1, 1))
            self.assertEqual(writer["callers"], [self.ref["caller_table"][0]["site"]])
            result = book.explain("raw", 0, 6)
            self.assertEqual(result["status"], "partial")
            spans = result["spans"]
            self.assertEqual([(s["path"][0]["offset"], s["path"][0]["length"]) for s in spans],
                             [(0, 1), (1, 2), (3, 2), (5, 1)])
            self.assertEqual([s["writer"] and s["writer"]["hit"] for s in spans], [None, 1, 2, None])
            self.assertEqual(spans[2]["writer"]["callers"], [self.ref["caller_table"][1]["site"]])
            self.assertEqual(book.explain("raw", 5)["status"], "unknown")
            whole = book.explain("out", 0)
            self.assertEqual(whole["status"], "complete")
            self.assertEqual(whole["spans"][0]["writer"], writer)
            self.assertEqual([(p["asset"], p["offset"], p["length"]) for p in whole["spans"][0]["path"]],
                             [("out", 0, 1), ("copy", 1, 1), ("raw", 1, 2)])
            with self.assertRaises(ValueError):
                book.trace("copy", selected)
            with self.assertRaises(ValueError):
                book.explain("raw", 5, 2)

    def check_first_outputs(self, report):
        self.assertEqual(report["status"], "recorded")
        self.assertCountEqual(report["spans"], [
            dict(asset="raw", offset=1, length=2, kind="direct"),
            dict(asset="copy", offset=1, length=1, kind="derived"),
            dict(asset="out", offset=0, length=1, kind="derived"),
        ])

    def test_reverse_lookup(self):
        pin = self.save()
        with Provenance.open(self.capture, expected=pin) as book:
            self.check_first_outputs(book.outputs("run", 1, 1))
            # The second write starts exactly where the first ends.
            result = book.outputs("run", 1, 2)
            self.assertEqual(result["status"], "recorded")
            self.assertEqual(result["spans"], [dict(asset="raw", offset=3, length=2, kind="direct")])

    def test_related_union_and_gaps(self):
        # Two contributing visits, with one unobserved byte on either side.
        # Each derived output appears once even if it depends on both writers.
        self.asset("mix", b"\n#")
        self.book.derive("mix", 0, 2, source="raw", source_offset=0, source_length=6)
        pin = self.save()
        with Provenance.open(self.capture, expected=pin) as book:
            formats = {"raw": "text", "mix": "text", "copy": "x:u8"}
            query = book.view("mix").text(1, 0)
            report = book.related("mix", query, coordinates=formats)
            self.assertEqual(report["trace"]["status"], "partial")
            self.assertEqual([s["writer"] and s["writer"]["hit"] for s in report["trace"]["spans"]],
                             [None, 1, 2, None])
            self.assertEqual([s["asset"] for s in report["effects"]], ["raw", "raw", "copy", "mix", "out"])
            accent, pair, copy, mix, out = report["effects"]
            self.assertEqual(accent["first"]["selector"], accent["last"]["selector"])
            self.assertEqual(accent["last"]["within"], 1)
            self.assertEqual(pair["last"]["selector"]["column"], 3)
            self.assertEqual(copy["first"]["selector"]["record"], 1)
            self.assertIsNone(mix["first"])
            self.assertEqual(mix["last"]["selector"]["line"], 1)
            self.assertNotIn("last", out)
            self.assertEqual(book.related("raw", book.view("raw").text(0, 0))["effects"], [])
            with self.assertRaises(ValueError):
                book.related("raw", query)
            for invalid in ({"missing": "text"}, {"raw": "typo"}, {"raw": None}, []):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    book.outputs("run", 1, 1, coordinates=invalid)

    def test_fork_preserves_original(self):
        pin = self.save()
        path = self.root / "extended.hva"
        with Provenance.open(self.capture, expected=pin) as parent:
            original = parent.verify()
            child = parent.fork()
            self.assertIsNone(child.summary()["root_sha256"])
            self.assertEqual(child.save(self.root / "copy.hva")["root_sha256"], pin)
            child.asset("other", parent.view("out"))
            child.derive("other", 0, 1, source="raw", source_offset=1, source_length=2)
            # Register another observed write in a previously unclaimed interval.
            child.record("raw", 0, 1, visits="run", frame=1, hit=1, values={"1": 1})
            after = child.save(path)["root_sha256"]
            self.assertNotEqual(pin, after)
            self.assertEqual(parent.verify(), original)
            self.assertEqual(parent.explain("raw", 0)["status"], "unknown")
            with self.assertRaises(ValueError):
                parent.asset("extra", parent.view("out"))
            with self.assertRaises((ValueError, OSError)):
                child.save(self.capture)
        with Provenance.open(path, expected=after) as child:
            self.assertEqual(child.explain("raw", 0)["status"], "complete")
            self.assertEqual(child.explain("other", 0)["spans"][0]["writer"]["hit"], 1)
            self.assertEqual(child.source("run"), self.source)
        with Provenance.open(self.capture, expected=pin) as parent:
            self.assertEqual(parent.verify(), original)

    def test_visit_without_output(self):
        self.book.record("raw", 1, 2, visits="run", frame=1, hit=1, values={"1": 1})
        pin = self.book.save(self.capture)["root_sha256"]
        with Provenance.open(self.capture, expected=pin) as book:
            report = book.outputs("run", 1, 2)
            self.assertEqual((report["status"], report["spans"]), ("unknown", []))
            with self.assertRaises(ValueError):
                book.outputs("run", 1, 3)

    def test_partial_derivation_across_segments(self):
        # Different pages keep the nested archive large enough to split the outer one too.
        data = b"".join(bytes([n]) * 4096 for n in range(256)) + b"~"
        self.asset("large", data)
        pos = len(data) - 2
        self.book.derive("large", pos, 2, source="raw", source_offset=0, source_length=3)
        pin = self.save()
        with Provenance.open(self.capture, expected=pin) as book:
            word = book.view("large").field("tag:u16be", 0, "tag", start=pos)
            self.assertEqual(word.value, 0xff7e)
            report = book.trace("large", word)
            self.assertEqual(report["status"], "partial")
            self.assertEqual([s["writer"] and s["writer"]["hit"] for s in report["spans"]], [None, 1])

    def test_sealed_sdk(self):
        pin = self.save()
        folder = self.root / "moved"
        folder.mkdir()
        path = self.capture.rename(folder / "relocated [é].hva")
        sdk = folder / "hive.zip"
        write_hive_zip(ROOT, sdk)
        env = dict(os.environ, PYTHONPATH=str(sdk), NIL_SDK=str(folder))

        def run(action, *args, expected=pin, reject=False):
            proc = subprocess.run([sys.executable, "-BS", "-m", "hive.provenance", action,
                                   path.name, "--expect-root", expected, *args],
                                  cwd=folder, capture_output=True, env=env, timeout=30)
            if reject:
                self.assertNotEqual(proc.returncode, 0)
                self.assertFalse(proc.stdout)
                self.assertTrue(json.loads(proc.stderr)["error"])
                return
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(proc.stderr)
            return json.loads(proc.stdout)

        self.assertEqual(run("inspect")["root_sha256"], pin)
        run("verify")
        self.check_first_outputs(run("outputs", "--visits", "run", "--frame", "1", "--hit", "1"))
        peers = run("related", "--asset", "out", "--text", "0", "0", "--as", "raw", "text")
        self.assertEqual(peers["trace"]["status"], "complete")
        first = peers["effects"][0]
        self.assertEqual(first["first"]["selector"]["column"], 1)
        self.assertEqual(first["last"]["within"], 1)
        effects = run("outputs", "--visits", "run", "--frame", "1", "--hit", "1", "--as", "raw", "text")
        self.assertEqual(effects["spans"], peers["effects"])
        run("related", "--asset", "out", "--text", "0", "0",
            "--as", "raw", "text", "--as", "raw", "text", reject=True)
        run("related", "--asset", "out", "--text", "0", "0", expected="0" * 64, reject=True)
        run("export", "--asset", "raw", "-o", "saved text.txt")
        self.assertEqual((folder / "saved text.txt").read_bytes(), "~éXY.".encode())
        hit = run("trace", "--asset", "raw", "--text", "0", "1")["spans"][0]["writer"]
        indirect = run("trace", "--asset", "out", "--offset", "0", "--length", "1")
        self.assertEqual(hit, indirect["spans"][0]["writer"])
        self.assertEqual(hit["hit"], 1)
        run("trace", "--asset", "raw", "--offset", "1", expected="0" * 64, reject=True)
        run("source", "--visits", "run", "-o", "restored.hvb")
        self.assertEqual((folder / "restored.hvb").read_bytes(), self.source)
        run("source", "--visits", "run", "-o", "restored.hvb", reject=True)
        # The header can still have the right pin when a referenced payload was lost.
        changed = bytearray(path.read_bytes())
        changed[-1] ^= 1
        path.write_bytes(changed)
        run("verify", reject=True)

    def test_asset_labels(self):
        for name in ("", "two words", "nested/name", ".", "a" * 65, "raw"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.book.asset(name, self.book.view("raw"))

    def test_input_mismatch(self):
        with self.assertRaises(ValueError):
            self.book.record("raw", 1, 2, visits="run", frame=1, hit=1, values={"1": True})
            self.book.save(self.capture)
        self.assertFalse(self.capture.exists())

    def test_next_cursor_mismatch(self):
        with self.assertRaises(ValueError):
            self.book.record("raw", 1, 2, visits="run", frame=1, hit=1, values={"1": 1}, following={"1": 4})
            self.book.save(self.capture)
        self.assertFalse(self.capture.exists())

    def test_overlap(self):
        with self.assertRaises(ValueError):
            self.book.record("raw", 1, 2, visits="run", frame=1, hit=1, values={"1": 1})
            self.book.record("raw", 2, 2, visits="run", frame=1, hit=2, values={"1": 3})
            self.book.save(self.capture)
        self.assertFalse(self.capture.exists())

    def test_cycle(self):
        with self.assertRaises(ValueError):
            self.book.derive("raw", 1, 1, source="out", source_offset=0, source_length=1)
            self.book.derive("out", 0, 1, source="raw", source_offset=1, source_length=1)
            self.book.save(self.capture)
        self.assertFalse(self.capture.exists())


if __name__ == "__main__":
    unittest.main()
