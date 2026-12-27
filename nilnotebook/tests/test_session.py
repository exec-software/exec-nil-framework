"""Exercise the private notebook transport without installing an SDK."""

import gc
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from nilnotebook.runner import CellError
from nilnotebook.session import Session, _exchange


# A second request demonstrates reuse of the very same subprocess. Raw bytes
# include both embedded newlines and the frame magic inside the payload.
_WORKER = r"""
import struct, sys, time
src, dst = sys.stdin.buffer, sys.stdout.buffer
def size():
    return struct.unpack('<I', src.read(4))[0]
count = 0
while magic := src.read(4):
    assert magic == b'NBS1'
    length = size()
    argv = [src.read(size()) for _ in range(size())]
    cell = src.read(length)
    count += 1
    if cell == b'wait':
        time.sleep(30)
    if cell == b'short':
        dst.write(struct.pack('<4sIII', b'NBS1', 0, 5, 0) + b'!')
        break
    if cell == b'large':
        dst.write(struct.pack('<4sIII', b'NBS1', 0, 0, 1048577))
        dst.flush()
        continue
    status = {b'error': 1, b'fatal': 2}.get(cell, 0)
    out = str(count).encode() + b':' + b'|'.join([cell, *argv]) + b'\r\n'
    err = b'failed\n' if status else b'warning\r\n'
    dst.write(struct.pack('<4sIII', b'NBS1', status, len(out), len(err)) + out + err)
    dst.flush()
"""


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.module = Path(tmp.name) / "cell.nil"
        self.module.write_bytes(b"input")
        self.stderr = io.StringIO()
        stderr = mock.patch("sys.stderr", self.stderr)
        stderr.start()
        self.addCleanup(stderr.stop)

    def worker(self, script=_WORKER):
        spawn = subprocess.Popen

        def start(command, **kwargs):
            self.assertEqual(command, ["nilinterpreter", "--notebook"])
            self.process = spawn([sys.executable, "-c", script], **kwargs)
            return self.process

        with mock.patch("nilnotebook.session.subprocess.Popen", side_effect=start):
            return Session(Path("nilinterpreter"), self.module.parent)

    def send(self, session, cell, args=(), timeout=5):
        self.module.write_bytes(cell)
        return session.run(self.module, list(args), time.monotonic() + timeout)

    def test_framing_and_recovery(self):
        session = self.worker()
        self.addCleanup(session.close)
        out = self.send(session, b'one\nNBS1', ["", "a b", "β\nc"])
        self.assertEqual(out, "1:one\nNBS1||a b|β\nc\n")
        self.assertEqual(self.stderr.getvalue(), "warning\n")
        with self.assertRaisesRegex(CellError, "2:error\nfailed"):
            self.send(session, b"error")
        self.assertFalse(session.closed)
        self.assertEqual(self.send(session, b"next"), "3:next\n")
        session.close()
        session.close()
        self.assertTrue(session.closed)
        self.assertEqual(self.process.returncode, 0)
        with self.assertRaisesRegex(CellError, "closed"):
            self.send(session, b"again")

    def test_argument_limits_do_not_send_partial_requests(self):
        session = self.worker()
        self.addCleanup(session.close)
        for args in ([""] * 4097, ["a\0b"], ["\ud800"], ["λ" * (1 << 19), "x"]):
            with self.assertRaises(CellError):
                self.send(session, b"skip", args)
        self.assertEqual(self.send(session, b"next"), "1:next\n")

    def test_module_limits_and_frame_larger_than_pipe_buffers(self):
        session = self.worker()
        self.addCleanup(session.close)
        with self.assertRaisesRegex(CellError, "empty"):
            self.send(session, b"")
        with self.module.open("wb") as stream:
            stream.truncate((32 << 20) + 1)
        with self.assertRaisesRegex(CellError, "32 MiB"):
            session.run(self.module, [], time.monotonic() + 5)
        payload = b"x" * 500000
        self.assertEqual(self.send(session, payload), "1:" + payload.decode() + "\n")

    def test_failed_or_incomplete_replies_close_worker(self):
        for cell, message in ((b"fatal", "failed"), (b"large", "invalid notebook"),
                              (b"short", "incomplete notebook")):
            with self.subTest(cell=cell):
                session = self.worker()
                self.addCleanup(session.close)
                with self.assertRaisesRegex(CellError, message):
                    self.send(session, cell)
                self.assertTrue(session.closed)
                self.assertIsNotNone(self.process.returncode)

    def test_old_sdk_reports_its_diagnostic(self):
        session = self.worker("import sys; sys.exit('Unknown nilinterpreter option: --notebook')")
        self.addCleanup(session.close)
        with self.assertRaisesRegex(CellError, r"(?s)SDK.*Unknown nilinterpreter option"):
            self.send(session, b"test")
        self.assertTrue(session.closed)

    def test_timeouts_cover_both_pipe_directions(self):
        for script, cell in ((_WORKER, b"wait"), ("import time; time.sleep(30)", b"x" * 2000000)):
            session = self.worker(script)
            self.addCleanup(session.close)
            with self.assertRaisesRegex(CellError, "timed out"):
                self.send(session, cell, timeout=0.3)
            self.assertTrue(session.closed)
            self.assertIsNotNone(self.process.returncode)

    def test_interrupt_reaps_worker(self):
        session = self.worker()
        self.addCleanup(session.close)
        with mock.patch("nilnotebook.session.time") as clock:
            clock.monotonic.side_effect = [time.monotonic(), KeyboardInterrupt]
            with self.assertRaises(KeyboardInterrupt):
                self.send(session, b"wait")
        self.assertTrue(session.closed)
        self.assertIsNotNone(self.process.returncode)

    def test_concurrent_requests_do_not_interleave_and_close_unblocks(self):
        session = self.worker()
        self.addCleanup(session.close)
        entered = threading.Event()
        errors = []

        def exchange(*args):
            entered.set()
            return _exchange(*args)

        def run():
            try:
                self.send(session, b"wait")
            except CellError as exc:
                errors.append(exc)

        with mock.patch("nilnotebook.session._exchange", side_effect=exchange):
            task = threading.Thread(target=run)
            task.start()
            try:
                self.assertTrue(entered.wait(2))
                with self.assertRaisesRegex(CellError, "already running"):
                    session.run(self.module, [], time.monotonic() + 1)
            finally:
                session.close()
                task.join(timeout=2)
        self.assertFalse(task.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsNotNone(self.process.returncode)

    def test_discarding_session_reaps_worker(self):
        session = self.worker()
        self.send(session, b"test")
        del session
        gc.collect()
        self.assertIsNotNone(self.process.returncode)
