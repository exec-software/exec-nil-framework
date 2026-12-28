"""One private, framed nilinterpreter process for a live notebook language."""

from __future__ import annotations

import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time
import weakref

from .runner import CellError, _OUTPUT_LIMIT, _stop


_MAGIC = b"NBS1"
_MODULE_LIMIT = 32 << 20
_ARGS_LIMIT = 1 << 20
_MAX_ARGS = 4096
_REPLY = struct.Struct("<4sIII")


def _request(module: Path, args: list[str]) -> tuple[bytearray, bytes]:
    if len(args) > _MAX_ARGS:
        raise CellError(f"At most {_MAX_ARGS} notebook arguments are supported")
    with module.open("rb") as stream:
        code = stream.read(_MODULE_LIMIT + 1)
    if not code:
        raise CellError("Notebook module is empty")
    if len(code) > _MODULE_LIMIT:
        raise CellError("Notebook module exceeds 32 MiB")
    header = bytearray(struct.pack("<4sII", _MAGIC, len(code), len(args)))
    remaining = _ARGS_LIMIT
    for arg in args:
        if "\0" in arg:
            raise CellError("Notebook arguments cannot contain NUL")
        if len(arg) > remaining:
            raise CellError("Notebook arguments exceed 1 MiB")
        try:
            data = arg.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise CellError("Notebook arguments must be valid UTF-8") from exc
        remaining -= len(data)
        if remaining < 0:
            raise CellError("Notebook arguments exceed 1 MiB")
        header.extend(struct.pack("<I", len(data)))
        header.extend(data)
    return header, code


def _read(stream, size: int) -> bytearray:
    data = bytearray(size)
    remaining = memoryview(data)
    while remaining:
        n = stream.readinto(remaining)
        if not n:
            raise EOFError("incomplete notebook response")
        remaining = remaining[n:]
    return data


def _exchange(process, request) -> tuple[int, str, str]:
    # Raw pipes make interrupt cleanup independent of buffered stream locks.
    # Both Windows and POSIX pipes can transfer less than a full frame.
    for part in request:
        remaining = memoryview(part)
        while remaining:
            n = process.stdin.write(remaining)
            if not n:
                raise BrokenPipeError("notebook request pipe closed")
            remaining = remaining[n:]
    magic, status, out_size, err_size = _REPLY.unpack(_read(process.stdout, _REPLY.size))
    if magic != _MAGIC or status > 2 or max(out_size, err_size) > _OUTPUT_LIMIT:
        raise ValueError("invalid notebook response header")

    def text(size: int) -> str:
        return _read(process.stdout, size).decode("utf-8", errors="replace").replace("\r\n", "\n")

    return status, text(out_size), text(err_size)


def _diagnostics(stream, startup: bytearray) -> None:
    # Program stderr travels inside each reply. Drain any process-level messages
    # separately, retaining a small prefix for startup errors from older SDKs.
    while chunk := stream.read(65536):
        startup.extend(chunk[:4096 - len(startup)])


def _release(process, reader, busy) -> None:
    # Idle workers exit on EOF. Interrupt requests can be blocked in either pipe.
    if busy.locked():
        _stop(process)
    else:
        process.stdin.close()
        try:
            process.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            _stop(process)
    reader.join(timeout=0.25)
    process.stdin.close()
    process.stdout.close()
    process.stderr.close()


class Session:
    """One request at a time. Only a complete reply can advance a live cell."""

    def __init__(self, interpreter: Path, cwd: Path):
        self._busy = threading.Lock()
        self._startup = bytearray()
        flags = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
                 else {"start_new_session": True})
        worker = subprocess.Popen(
            [str(interpreter), "--notebook"], cwd=cwd, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0, **flags,
        )
        self._worker = worker
        reader = threading.Thread(target=_diagnostics, args=(worker.stderr, self._startup),
                                  daemon=True)
        try:
            reader.start()
        except BaseException:
            _stop(worker)
            worker.stdin.close()
            worker.stdout.close()
            worker.stderr.close()
            raise
        # No bound method here. A discarded Runner must not keep itself alive.
        self._release = weakref.finalize(self, _release, worker, reader, self._busy)

    @property
    def closed(self) -> bool:
        return not self._release.alive

    def close(self) -> None:
        self._release()

    def run(self, module: Path, args: list[str], deadline: float) -> str:
        if not self._busy.acquire(blocking=False):
            raise CellError("This notebook interpreter is already running a cell")
        try:
            if self.closed:
                raise CellError("Notebook interpreter is closed")
            request = _request(module, args)
            result = []
            done = threading.Event()

            def exchange():
                try:
                    result.append(_exchange(self._worker, request))
                except Exception as exc:
                    result.append(exc)
                finally:
                    done.set()

            # The deadline must cover *both* writing the request and waiting
            # for the reply. Pipe readiness selectors are unavailable on Windows.
            try:
                if time.monotonic() >= deadline:
                    raise CellError("nilinterpreter timed out")
                threading.Thread(target=exchange, daemon=True).start()
                if not done.wait(deadline - time.monotonic()):
                    raise CellError("nilinterpreter timed out")
                reply = result[0]
                if isinstance(reply, Exception):
                    self.close()
                    detail = self._startup.decode(errors="replace").strip()
                    raise CellError(f"nilinterpreter: {reply}. This requires an SDK with "
                                    f"--notebook support.\n{detail}".rstrip()) from reply
                status, output, diagnostic = reply
                if not status:
                    if diagnostic:
                        sys.stderr.write(diagnostic)
                    return output
            except BaseException:
                self.close()
                raise
            if status == 2:
                self.close()
            detail = "\n".join(s.rstrip() for s in (output, diagnostic) if s.strip())
            raise CellError(detail or "nilinterpreter failed to execute this cell")
        finally:
            self._busy.release()
