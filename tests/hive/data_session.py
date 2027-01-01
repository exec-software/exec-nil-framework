#!/usr/bin/env python3
"""Exercise in-memory data revisions, rollback and publication with the sealed SDK."""

from contextlib import ExitStack
import gc
import json
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import weakref
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(Path(__file__).resolve().parent)]
from hive.archive import DataArchive, pack_chunks
from hive.data_session import DataSession
from hive.incremental import recompute
from hive.provenance import Provenance
from hive.views import AssetView
from hive_sdk import write_hive_zip
from provenance import fixture


class Sessions(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.folder = Path(self.stack.enter_context(TemporaryDirectory(prefix="data session ")))
        self.book = Provenance()
        source, visits = fixture()
        self.book.visits("run", visits, source=source)
        for name, data in (("old", b"abcd"), ("new", b"axcD"), ("twin", b"abcd"),
                           ("mid", b"[AB:CD]"), ("leaf", b"a-b-cd")):
            path = self.folder / name
            root = pack_chunks([data], path, size=len(data))["root_sha256"]
            self.book.asset(name, AssetView(self.stack.enter_context(DataArchive.open(path, expected=root))))
        for name, hit in (("old", 1), ("new", 2), ("twin", 2)):
            self.book.record(name, 0, 4, visits="run", frame=1, hit=hit, values={"1": 2 * hit - 1})
        # The second transform reads only a subset of each first-stage output.
        for start, dest in ((0, 1), (2, 4)):
            self.book.derive("mid", dest, 2, source="old", source_offset=start, source_length=2)
        for pos, start, width in ((0, 1, 1), (2, 2, 1), (4, 4, 2)):
            self.book.derive("leaf", pos, width, source="mid", source_offset=start, source_length=width)
        self.upper, self.lower = Mock(side_effect=bytes.upper), Mock(side_effect=bytes.lower)
        self.targets = {"leaf": ("next-leaf", self.lower), "mid": ("next-mid", self.upper)}

    def session(self, history=8):
        return DataSession(self.book, sources={"old": "draft"}, targets=self.targets, history=history)

    def check_data(self, session, source):
        mid = b"[" + source[:2].upper() + b":" + source[2:].upper() + b"]"
        leaf = source[:1].lower() + b"-" + source[1:2].lower() + b"-" + source[2:].lower()
        for slot, data in (("old", source), ("mid", mid), ("leaf", leaf)):
            view = session.view(slot)
            self.assertEqual(view.read(0, view.size), data)

    def writer(self, session, column=0):
        selection = session.view("leaf").text(0, column)
        span, = session.trace("leaf", selection)["spans"]
        return span["writer"]

    @unittest.skipUnless(sys.implementation.name == "cpython", "requires reference counting")
    def test_discarded_text_views_release_decoded_blocks_without_cyclic_gc(self):
        with self.session(history=0) as live:
            if gc.isenabled():
                self.addCleanup(gc.enable)
                gc.disable()
            for revision, value in enumerate((b"x", b"y", b"z")):
                view = live.view("leaf")
                view.text(0, 0)
                refs = [weakref.ref(view), weakref.ref(view._text), weakref.ref(view._text._block(0))]
                del view
                live.patch({"old": [(0, value)]}, expected_revision=revision)
                self.assertTrue(all(ref() is None for ref in refs))

    def test_bind_freeze_and_reopen(self):
        before = self.book.verify()
        dest, oracle = self.folder / "frozen", self.folder / "oracle"
        with self.session() as s:
            self.assertEqual(s.revision, 0)
            self.check_data(s, b"abcd")
            self.assertEqual(self.writer(s)["hit"], 1)
            stale = s.view("leaf").text(0, 2)
            result = s.bind({"old": "new"}, expected_revision=0)
            self.assertEqual(result["revision"], 1)
            self.check_data(s, b"axcD")
            # Only b -> x changes downstream bytes. cd -> cD still produces CD.
            self.lower.assert_called_once_with(b"X")
            self.assertEqual(result["targets"]["leaf"]["recomputed"], 1)
            self.assertEqual(result["targets"]["leaf"]["reused"], 2)
            self.assertEqual(result["targets"]["mid"]["changed_bytes"], 1)
            self.assertEqual(self.writer(s, 4)["hit"], 2)
            with self.assertRaises(ValueError):
                s.trace("leaf", stale)
            pin = s.freeze(dest, expected_revision=1)["root_sha256"]
            self.assertEqual(s.revision, 1)
            with self.assertRaises(FileExistsError):
                s.freeze(dest, expected_revision=1)
            self.assertEqual(s.revision, 1)
            s.bind({"old": "old"}, expected_revision=1)
            self.assertEqual(self.writer(s)["hit"], 1)
        self.assertEqual(before, self.book.verify())
        with recompute(self.book, sources={"old": "new"}, targets=self.targets) as (child, _):
            self.assertEqual(child.save(oracle)["root_sha256"], pin)
        self.assertEqual(oracle.read_bytes(), dest.read_bytes())
        with Provenance.open(dest, expected=pin) as capture:
            self.assertEqual(capture.explain("next-leaf", 4)["spans"][0]["writer"]["hit"], 2)

    def test_no_op_and_writer_rebinding(self):
        with self.session() as s:
            s.bind({"old": "twin"}, expected_revision=0)
            report = s.patch({"old": [(1, b"b")]}, expected_revision=1)
            self.assertEqual(report["revision"], 2)
            self.assertEqual(self.writer(s)["hit"], 2)
            self.upper.assert_not_called()
            self.lower.assert_not_called()
            # Equal bytes after a manual change do not restore an observed writer.
            s.patch({"old": [(0, b"A")]}, expected_revision=2)
            s.patch({"old": [(0, b"a")]}, expected_revision=3)
            self.check_data(s, b"abcd")
            self.assertIsNone(self.writer(s))
            self.lower.assert_not_called()
            s.bind({"old": "old"}, expected_revision=4)
            self.assertEqual(self.writer(s)["hit"], 1)

    def test_unobserved_edits_and_snapshot_isolation(self):
        dest = self.folder / "scratch"
        with self.session() as s:
            saved = s.view("leaf")
            s.patch({"old": [(3, b"z"), (1, b"y")]}, expected_revision=0)
            self.check_data(s, b"aycz")
            self.assertEqual(saved.read(0, saved.size), b"a-b-cd")
            for pos in (0, 2, 4):
                self.assertIsNone(self.writer(s, pos))
            pin = s.freeze(dest, expected_revision=1)["root_sha256"]
            s.undo(expected_revision=1)
            self.assertEqual(self.writer(s)["hit"], 1)
        with Provenance.open(dest, expected=pin) as capture:
            self.assertEqual(capture.view("draft").read(0, 4), b"aycz")
            self.assertEqual(capture.explain("next-leaf", 0, 6)["status"], "unknown")
            self.assertEqual(capture.explain("leaf", 0)["status"], "complete")
            self.assertEqual(capture.explain("next-leaf", 2)["spans"][0]["path"][-1]["asset"], "draft")

    def test_repeated_edits_without_publishing(self):
        rng = random.Random(147)
        data = bytearray(b"abcd")
        with self.session(history=0) as s, patch.object(Provenance, "save", side_effect=AssertionError), \
                patch.object(DataArchive, "replace_many", side_effect=AssertionError):
            for revision in range(50):
                start = rng.randrange(len(data))
                stop = rng.randrange(start + 1, len(data) + 1)
                data[start:stop] = bytes(rng.randrange(256) for _ in range(stop - start))
                s.patch({"old": [(start, bytes(data[start:stop]))]}, expected_revision=revision)
                self.check_data(s, bytes(data))
            with self.assertRaises(ValueError):
                s.undo(expected_revision=s.revision)
            self.assertEqual(s.revision, 50)

    def test_history_and_branching(self):
        with self.session(history=2) as s:
            s.bind({"old": "new"}, expected_revision=0)
            s.patch({"old": [(0, b"y")]}, expected_revision=1)
            s.patch({"old": [(1, b"z")]}, expected_revision=2)
            self.upper.reset_mock()
            self.lower.reset_mock()
            self.assertEqual(s.undo(expected_revision=3)["revision"], 4)
            self.check_data(s, b"yxcD")
            s.undo(expected_revision=4)
            self.assertEqual(self.writer(s)["hit"], 2)
            with self.assertRaises(ValueError):
                s.undo(expected_revision=5)
            self.assertEqual(s.redo(expected_revision=5)["revision"], 6)
            self.assertIsNone(self.writer(s))
            self.upper.assert_not_called()
            self.lower.assert_not_called()
            s.patch({"old": [(0, b"w")]}, expected_revision=6)
            with self.assertRaises(ValueError):
                s.redo(expected_revision=7)
            self.check_data(s, b"wxcD")

    def test_rejected_transactions_leave_redo_intact(self):
        with self.session() as s:
            s.bind({"old": "new"}, expected_revision=0)
            s.undo(expected_revision=1)
            for edits in ({"old": [(0, b"x"), (0, b"y")]}, {"old": [(4, b"y")]}, {"mid": [(0, b"z")]}):
                with self.subTest(edits=edits), self.assertRaises(ValueError):
                    s.patch(edits, expected_revision=2)
            with self.assertRaises(ValueError):
                s.bind({"old": "leaf"}, expected_revision=2)
            for result, error in ((RuntimeError("conversion failed"), RuntimeError), (b"wrong", ValueError)):
                self.lower.side_effect = [result]
                with self.assertRaises(error):
                    s.patch({"old": [(0, b"z")]}, expected_revision=2)
                self.assertEqual(s.revision, 2)
                self.check_data(s, b"abcd")
                self.assertEqual(self.writer(s)["hit"], 1)
            s.redo(expected_revision=2)
            self.check_data(s, b"axcD")

    def test_stale_revisions(self):
        path = self.folder / "stale"
        with self.session() as s:
            s.bind({"old": "new"}, expected_revision=0)
            s.undo(expected_revision=1)
            self.upper.reset_mock()
            for fn, args in ((s.bind, ({"old": "new"},)), (s.patch, ({"old": [(1, b"y")]},)),
                             (s.undo, ()), (s.redo, ()), (s.freeze, (path,))):
                with self.subTest(fn=fn), self.assertRaises(ValueError):
                    fn(*args, expected_revision=0)
            self.assertFalse(path.exists())
            self.assertEqual(s.revision, 2)
            self.upper.assert_not_called()
            s.redo(expected_revision=2)
            self.check_data(s, b"axcD")

    def test_atomic_multi_source_binding(self):
        # One asset has two sources. A rebind must consult the original names
        # for both even when the two identities are exchanged.
        self.book.asset("pair", self.book.view("old"))
        self.book.derive("pair", 0, 2, source="old", source_offset=0, source_length=2)
        self.book.derive("pair", 2, 2, source="new", source_offset=2, source_length=2)
        sources = {"old": "left", "new": "right"}
        with DataSession(self.book, sources=sources, targets={"pair": ("result", bytes.lower)}) as s:
            s.bind({"old": "new", "new": "old"}, expected_revision=0)
            self.assertEqual(s.view("pair").read(0, 4), b"axcd")
            for column, hit in ((0, 2), (2, 1)):
                span, = s.trace("pair", s.view("pair").text(0, column))["spans"]
                self.assertEqual(span["writer"]["hit"], hit)
            with self.assertRaises(ValueError):
                s.patch({"old": [(0, b"f")], "new": [(4, b"s")]}, expected_revision=1)
            self.assertEqual(s.revision, 1)
            self.assertEqual(s.view("pair").read(0, 4), b"axcd")
            s.patch({"old": [(0, b"f")], "new": [(3, b"s")]}, expected_revision=1)
            self.assertEqual(s.view("pair").read(0, 4), b"fxcs")
            self.assertEqual(s.trace("pair", s.view("pair").text(0, 0, 4))["status"], "unknown")

    def test_overlapping_dependencies_run_once_per_output(self):
        self.book.asset("fan", self.book.view("old"))
        # The first output depends on all four bytes, the others on one each.
        for i, width in enumerate((4, 1, 1, 1)):
            self.book.derive("fan", i, 1, source="old", source_offset=i, source_length=width)
        head = Mock(side_effect=lambda data: data[:1])
        with DataSession(self.book, sources={"old": "draft"}, targets={"fan": ("next", head)}) as s:
            report = s.patch({"old": [(3, b"y"), (1, b"x")]}, expected_revision=0)
            self.assertEqual(s.view("fan").read(0, 4), b"axcy")
            self.assertEqual([args[0] for args, _ in head.call_args_list], [b"axcy", b"x", b"y"])
            self.assertEqual(report["targets"]["fan"]["recomputed"], 3)
            self.assertEqual(report["targets"]["fan"]["changed_ranges"], 2)

    def test_callback_cannot_publish_or_reenter_during_update(self):
        dest = self.folder / "partial"
        with self.session() as s:
            def observe(data):
                self.check_data(s, b"abcd")
                for operation in (s.close, lambda: s.freeze(dest, expected_revision=0),
                                  lambda: s.bind({"old": "old"}, expected_revision=0)):
                    with self.assertRaises(ValueError):
                        operation()
                return data.lower()

            self.lower.side_effect = observe
            s.patch({"old": [(0, b"x")]}, expected_revision=0)
            self.lower.assert_called_once_with(b"X")
            self.assertFalse(dest.exists())
            self.check_data(s, b"xbcd")
        with self.assertRaises(ValueError):
            s.view("old")
        self.assertEqual(self.book.view("old").read(0, 4), b"abcd")

    def test_moving_projection_and_fixed_targets_share_one_revision(self):
        image = self.book.view("old").archive.overlay([(0, b".#..")])
        self.book.asset("picture", AssetView(image))
        self.book.derive("picture", 1, 1, source="old", source_offset=1, source_length=1)

        def move(picture, old, new):
            columns = {b"b": 1, b"x": 2, b"y": 3}
            left, right = (columns[v.read(1, 1)] for v in (old, new))
            self.assertEqual(picture.read(left, 1), b"#")
            edits = [] if left == right else [(right, b"#"), (left, b".")]
            return iter(edits), iter([(right, 1, 1, 1)])

        project = Mock(side_effect=move)
        dest = self.folder / "moving"
        with DataSession(self.book, sources={"old": "draft"}, targets=self.targets,
                         projections={"picture": ("preview", "old", project)}) as s:
            def pixel(column):
                selection = s.view("picture").text(0, column)
                return s.trace("picture", selection)["spans"][0]

            self.assertEqual(pixel(1)["writer"]["hit"], 1)
            s.bind({"old": "new"}, expected_revision=0)
            self.check_data(s, b"axcD")
            self.assertEqual(s.view("picture").read(0, 4), b"..#.")
            self.assertEqual(len(pixel(1)["path"]), 1)
            self.assertEqual(pixel(2)["writer"]["hit"], 2)
            s.patch({"old": [(1, b"y")]}, expected_revision=1)
            self.check_data(s, b"aycD")
            self.assertEqual(s.view("picture").read(0, 4), b"...#")
            self.assertEqual(len(pixel(2)["path"]), 1)
            self.assertIsNone(pixel(3)["writer"])
            self.assertEqual(pixel(3)["path"][-1], dict(asset="draft", offset=1, length=1))
            s.undo(expected_revision=2)
            self.assertEqual(pixel(2)["writer"]["hit"], 2)
            s.redo(expected_revision=3)
            pin = s.freeze(dest, expected_revision=4)["root_sha256"]
            self.assertEqual(project.call_count, 3)
        with Provenance.open(dest, expected=pin) as book:
            self.assertEqual(book.view("preview").read(0, 4), b"...#")
            self.assertEqual(book.explain("picture", 1)["spans"][0]["writer"]["hit"], 1)
            self.assertEqual(book.explain("preview", 3)["status"], "unknown")
            self.assertEqual(book.explain("preview", 3)["spans"][0]["path"][-1]["asset"], "draft")

    def test_identical_pixels_can_change_owners_without_a_fixed_target(self):
        def owners(picture, old, new):
            # Both commands draw the same color. The last writer can still move.
            source = 2 if new.read(1, 1) == b"x" else 0
            return [(0, picture.read(0, 1))], [(3, 1, 3, 1), (0, 1, source, 1)]

        project = Mock(side_effect=owners)
        dest = self.folder / "same"
        with DataSession(self.book, sources={"old": "draft"}, targets={},
                         projections={"leaf": ("preview", "old", project)}) as s:
            def owner():
                span, = s.trace("leaf", s.view("leaf").text(0, 0))["spans"]
                return span["path"][-1], span["writer"]

            original = s.view("leaf").archive.root_sha256
            self.assertEqual(owner()[1]["hit"], 1)
            s.bind({"old": "twin"}, expected_revision=0)
            self.assertEqual(owner()[1]["hit"], 2)
            s.patch({"old": [(1, b"b")]}, expected_revision=1)
            self.assertEqual(project.call_count, 1)
            s.patch({"old": [(1, b"x")]}, expected_revision=2)
            self.assertEqual(owner(), (dict(asset="draft", offset=2, length=1), None))
            # Same scratch name, same output bytes, different source range.
            s.patch({"old": [(1, b"b")]}, expected_revision=3)
            self.assertEqual(owner(), (dict(asset="draft", offset=0, length=1), None))
            s.undo(expected_revision=4)
            self.assertEqual(owner()[0]["offset"], 2)
            s.bind({"old": "new"}, expected_revision=5)
            self.assertEqual(owner()[1]["hit"], 2)
            self.assertEqual(s.view("leaf").archive.root_sha256, original)
            pin = s.freeze(dest, expected_revision=6)["root_sha256"]
        with Provenance.open(dest, expected=pin) as book:
            span, = book.explain("preview", 0)["spans"]
            self.assertEqual(span["path"][-1], dict(asset="new", offset=2, length=1))
            self.assertEqual(span["writer"]["hit"], 2)
            self.assertEqual(book.explain("preview", 1, 2)["status"], "unknown")

    def test_projection_failure_rolls_back_all_targets_and_preserves_redo(self):
        self.book.asset("picture", self.book.view("old"))
        project = Mock(side_effect=lambda out, old, new: ([(0, new.read(0, 4))], [(0, 4, 0, 4)]))
        with DataSession(self.book, sources={"old": "draft"}, targets=self.targets,
                         projections={"picture": ("preview", "old", project)}) as s:
            s.bind({"old": "new"}, expected_revision=0)
            s.undo(expected_revision=1)
            selection = s.view("picture").text(0, 0)
            for ranges in ([(0, 1, 0)], [(0, 2, 0, 1), (1, 1, 1, 1)], [(4, 1, 0, 1)], [(0, 1, 3, 2)],
                           [(0, 0, 0, 1)], [(0, 1, 0, 0)], [(True, 1, 0, 1)]):
                project.side_effect = [([(0, b"z")], ranges)]
                with self.subTest(ranges=ranges), self.assertRaises(ValueError):
                    s.patch({"old": [(0, b"z")]}, expected_revision=2)
                self.assertEqual(s.revision, 2)
                self.check_data(s, b"abcd")
                self.assertEqual(s.trace("picture", selection)["spans"][0]["writer"]["hit"], 1)
            for edits in ([(0, b"zz"), (1, b"x")], [(3, b"xx")], [(0, bytearray(b"z"))]):
                project.side_effect = [(edits, [])]
                with self.subTest(edits=edits), self.assertRaises(ValueError):
                    s.patch({"old": [(0, b"z")]}, expected_revision=2)
            project.side_effect = RuntimeError("projection failed")
            with self.assertRaisesRegex(RuntimeError, "projection failed"):
                s.patch({"old": [(0, b"z")]}, expected_revision=2)
            self.assertEqual(s.view("picture").read(0, 4), b"abcd")
            s.redo(expected_revision=2)
            self.check_data(s, b"axcD")
            self.assertEqual(s.view("picture").read(0, 4), b"axcD")

    def test_invalid_projection_configuration_and_changed_baseline(self):
        project = Mock(return_value=([], []))
        for slot, dest, source in (("leaf", "old", "old"), ("leaf", "draft", "old"),
                                   ("leaf", "preview", "missing"), ("old", "preview", "old")):
            with self.subTest(slot=slot, dest=dest, source=source), self.assertRaises(ValueError):
                DataSession(self.book, sources={"old": "draft"}, targets={},
                            projections={slot: (dest, source, project)})
        project.assert_not_called()
        project.return_value = ([(0, b"z")], [])
        with self.assertRaises(ValueError):
            DataSession(self.book, sources={"old": "draft"}, targets={},
                        projections={"leaf": ("preview", "old", project)})
        self.assertEqual(self.book.view("leaf").read(0, 6), b"a-b-cd")

    def test_projection_budgets_include_templates_and_cached_maps(self):
        first = Mock(return_value=([], [(0, 1, 0, 1)]))
        second = Mock(return_value=([], [(0, 1, 0, 1)]))
        options = dict(sources={"old": "left", "new": "right"}, targets={},
                       projections={"mid": ("top", "old", first), "leaf": ("bottom", "new", second)})
        # Two four-byte sources and both output templates occupy 21 logical bytes.
        with patch("hive.data_session.MAX_REPORT_BYTES", 20), self.assertRaises(ValueError):
            DataSession(self.book, **options)
        first.assert_not_called()
        second.assert_not_called()
        limit = self.book.summary()["edges"] + 2
        with patch("hive.data_session._MAX_EDGES", limit), DataSession(self.book, **options) as s:
            # The second source stays unchanged. Its cached span still consumes a slot.
            first.return_value = ([], [(0, 1, 0, 1), (1, 1, 1, 1)])
            with self.assertRaisesRegex(ValueError, "too many projection ranges"):
                s.patch({"old": [(1, b"x")]}, expected_revision=0)
            self.assertEqual(s.revision, 0)
            first.return_value = ([], [])
            report = s.patch({"old": [(1, b"x")]}, expected_revision=0)
            self.assertTrue(report["targets"]["mid"]["projected"])
            self.assertFalse(report["targets"]["leaf"]["projected"])
            self.assertEqual(len(s.trace("mid", s.view("mid").text(0, 0))["spans"][0]["path"]), 1)
            second.assert_called_once()

    def test_projection_reuses_checked_edges_only_under_the_same_binding(self):
        def project(output, old, new):
            # The first marker stays fixed. The second moves alone.
            column = new.read(0, 1)[0] % 3 + 1
            return [], [(0, 1, 0, 1), (column, 1, 1, 1)]

        with DataSession(self.book, sources={"old": "draft"}, targets={},
                         projections={"leaf": ("preview", "old", project)}) as live:
            live.patch({"old": [(0, b"b")]}, expected_revision=0)
            with patch.object(Provenance, "_derived", autospec=True, side_effect=Provenance._derived) as make:
                live.patch({"old": [(0, b"c")]}, expected_revision=1)
                self.assertEqual(make.call_count, 1)
                # Include the cached edge in the same index budget as a fresh build.
                with patch("hive.provenance._MAX", live._book._metadata_bytes - 1):
                    with self.assertRaisesRegex(ValueError, "too many provenance edges"):
                        live.patch({"old": [(0, b"d")]}, expected_revision=2)
                self.assertEqual(live.revision, 2)
                make.reset_mock()
                live.bind({"old": "twin"}, expected_revision=2)
                self.assertEqual(make.call_count, 2)
                self.assertEqual(self.writer(live)["hit"], 2)

    def test_sealed_sdk(self):
        pin = self.book.save(self.folder / "capture")["root_sha256"]
        write_hive_zip(ROOT, self.folder / "hive.zip")
        script = """
import json, sys
sys.path.insert(0, 'hive.zip')
from hive.data_session import DataSession
from hive.provenance import Provenance
def project(picture, old, new):
    return [(0, new.read(0, 1))], [(0, 1, 0, 1)]
with Provenance.open('capture', expected=sys.argv[1]) as book:
    with DataSession(book, sources={'old': 'draft'}, targets={'mid': ('next', bytes.upper)},
                     projections={'leaf': ('preview', 'old', project)}) as s:
        s.patch({'old': [(0, b'x')]}, expected_revision=0)
        print(json.dumps(s.freeze('frozen', expected_revision=1)))
"""
        result = subprocess.run([sys.executable, "-IBS", "-c", script, pin], cwd=self.folder,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        with Provenance.open(self.folder / "frozen", expected=json.loads(result.stdout)["root_sha256"]) as book:
            self.assertEqual(book.view("next").read(0, 7), b"[XB:CD]")
            self.assertEqual(book.view("preview").read(0, 6), b"x-b-cd")
            self.assertEqual(book.explain("preview", 0)["spans"][0]["path"][-1]["asset"], "draft")


if __name__ == "__main__":
    unittest.main()
