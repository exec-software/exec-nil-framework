"""Run one trusted notebook cell with the installed NIL compiler and strict VM.

Ny and Matrix have independent live interpreters. Complete programs, textual
NIL and explicitly fresh cells are isolated. Limits protect responsiveness.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .session import Session


class CellError(RuntimeError):
    """Tool discovery, compilation or execution failed."""


# Limit each stream independently so there is room for diagnostics even when
# a program writes a great deal to stdout.
_OUTPUT_LIMIT = 1 << 20
_WRAPPERS = {
    "ny": ("module notebook", "fn main() -> i32", "return 0\nend fn"),
    "matrix": (
        "book notebook",
        "main returns override integer begin paragraph",
        "give 0\nend paragraph",
    ),
}

# Each new scope sees earlier bindings and can shadow them when rerun. The
# compiler checks the whole source. The interpreter executes only the suffix.
_LIVE = {
    "ny": ("fn nil_notebook_barrier() -> void\nend fn",
           "if true then", "nil_notebook_barrier()", "end if"),
    "matrix": ("nil-notebook-barrier begin paragraph\nend paragraph",
               "when yes then", "evaluate nil-notebook-barrier with nothing", "end when"),
}


def _live_source(language: str, definitions: dict[str, str], cells: list[str]) -> str:
    if len(cells) > 128:
        raise CellError(f"Live cell limit reached. Run %nil_reset {language} or use --fresh.")
    header, entry, end = _WRAPPERS[language]
    marker, opening, boundary, closing = _LIVE[language]
    lines = [header, *definitions.values(), marker, entry]
    for cell in cells:
        lines.extend((opening, cell, boundary))
    lines.extend([closing] * len(cells))
    lines.extend((end, ""))
    unit = "\n".join(lines)
    if len(unit.encode("utf-8")) > 1 << 20:
        raise CellError(f"Live source exceeds 1 MiB. Run %nil_reset {language} or use --fresh.")
    return unit


def _tool(name: str, sdk: Path | None) -> Path:
    if sdk is None:
        found = shutil.which(name)
        if found:
            return Path(found).resolve()
        raise CellError(f"Cannot find {name}. Set NIL_SDK to the SDK root or add it to PATH.")
    path = sdk / (name + ".exe" if os.name == "nt" else name)
    if not path.is_file() or not os.access(path, os.X_OK):
        raise CellError(f"Cannot run {name} at {path}. Check the NIL SDK root.")
    return path


def _stop(process: subprocess.Popen) -> None:
    if os.name == "nt":
        # A notebook can run without a Windows console. Terminate directly
        # when there is no console to receive a group break.
        try:
            process.send_signal(signal.CTRL_BREAK_EVENT)
            process.wait(timeout=0.2)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def _execute(command: list[str], cwd: Path, deadline: float, *, env=None) -> str:
    """Drain both pipes concurrently, even on hosts without selectable pipes."""
    name = Path(command[0]).stem
    if time.monotonic() >= deadline:
        raise CellError(f"Cell timed out before starting {name}")
    flags = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
             else {"start_new_session": True})
    process = subprocess.Popen(
        command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, env=env, **flags,
    )
    stdout, stderr = bytearray(), bytearray()
    overflow = threading.Event()
    changed = threading.Event()

    def read(stream, data: bytearray) -> None:
        with stream:
            while chunk := stream.read1(65536):
                if len(data) + len(chunk) > _OUTPUT_LIMIT:
                    overflow.set()
                    break
                data.extend(chunk)
        changed.set()

    readers = [threading.Thread(target=read, args=pair, daemon=True) for pair in
               ((process.stdout, stdout), (process.stderr, stderr))]
    try:
        for reader in readers:
            reader.start()
        # Wait for pipe EOF before reaping. If a descendant holds either
        # stream open, the same deadline and process group still apply.
        while any(r.is_alive() for r in readers) or process.poll() is None:
            if overflow.is_set():
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CellError(f"{name} timed out")
            changed.wait(min(remaining, 0.05))
            changed.clear()
        if overflow.is_set():
            raise CellError(f"{name} exceeded the {_OUTPUT_LIMIT}-byte output limit")
    except BaseException:
        _stop(process)
        raise
    finally:
        for reader in readers:
            if reader.is_alive():
                reader.join(timeout=0.25)

    out = stdout.decode("utf-8", errors="replace")
    error = stderr.decode("utf-8", errors="replace").replace("\r\n", "\n")
    if process.returncode:
        detail = "\n".join(part.rstrip() for part in (out, error) if part.strip())
        raise CellError(f"{name} exited with status {process.returncode}\n{detail}".rstrip())
    if error:
        sys.stderr.write(error)
    return out.replace("\r\n", "\n")


def _validate_definitions(module: Path) -> None:
    # The compiler accepts Ny top-level statements as anonymous functions
    # and leaves duplicate labels to the loader. Validate these without
    # executing initializers from a definition cell.
    labels = set()
    with module.open("rb") as stream:
        for line in stream:
            if not line.startswith(b"function "):
                continue
            label = re.split(rb"[\s(:]", line[9:].lstrip(), maxsplit=1)[0]
            if label.endswith(b"__anonymous_top_level"):
                raise CellError("A definition cell can contain declarations and imports only")
            if label == b"notebook__nil_notebook_barrier":
                raise CellError("The nil_notebook_barrier name is reserved for cell boundaries")
            if label in labels:
                raise CellError(f"Duplicate function in definition cell: {label.decode(errors='replace')}")
            labels.add(label)


class Runner:
    """Own the kernel's live Ny and Matrix bindings and declaration blocks."""

    def __init__(self, sdk: Path | None = None, *, timeout: float = 30):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        self.timeout = timeout
        root = sdk if sdk is not None else os.environ.get("NIL_SDK")
        self.sdk = Path(root).expanduser().resolve() if root else None
        self._definitions: dict[str, dict[str, str]] = {lang: {} for lang in _WRAPPERS}
        self._history: dict[str, list[str]] = {lang: [] for lang in _WRAPPERS}
        self._sessions: dict[str, tuple[Path, Session]] = {}

    def _close(self, language: str) -> None:
        self._history[language].clear()
        active = self._sessions.pop(language, None)
        if active:
            active[1].close()

    def reset(self, language: str | None = None) -> None:
        """Close one or both interpreters and forget their named declarations."""
        if language is not None and language not in _WRAPPERS:
            raise CellError("Use %nil_reset, %nil_reset ny or %nil_reset matrix")
        for name in ([language] if language else _WRAPPERS):
            self._close(name)
            self._definitions[name].clear()

    def _run_live(self, language: str, cwd: Path, module: Path, interpreter: Path,
                  cells: list[str], args: list[str], deadline: float) -> str:
        from .session import Session

        if language not in self._sessions:
            self._sessions[language] = (cwd, Session(interpreter, cwd))
        root, session = self._sessions[language]
        if root != cwd:
            raise CellError(f"The {language} session started in {root}. "
                            f"Return there or run %nil_reset {language}.")
        try:
            result = session.run(module, args, deadline)
            self._history[language] = cells
            return result
        finally:
            if session.closed:
                had_state = bool(self._history[language])
                self._close(language)
                if had_state:
                    print(f"The {language} interpreter stopped. Live values were cleared. "
                          "Named definitions remain available.", file=sys.stderr)

    def run(self, language: str, source: str, *, define: str | None = None,
            program: bool = False, fresh: bool = False, args: list[str] | None = None) -> str:
        """Compile and run a cell, or check and remember a declaration block.

        The current notebook directory is used for imports and program I/O.
        Complete programs and textual NIL run independently of stored blocks.
        """
        if language not in (*_WRAPPERS, "nil"):
            raise CellError(f"Unsupported NIL cell language: {language}")
        if fresh and (language == "nil" or program or define is not None):
            raise CellError("--fresh applies only to Ny or Matrix statement cells")
        live = language in _WRAPPERS and not (program or fresh) and define is None
        if define is not None:
            if language == "nil" or program or args:
                raise CellError("Definitions require a Ny or Matrix cell without program arguments")
            if not define.strip() or len(define.splitlines()) != 1 or not source.strip():
                raise CellError("Expected a definition name and a nonempty declaration block")
        if "\0" in source or any("\0" in arg for arg in args or []):
            raise CellError("Cell source and arguments cannot contain NUL")
        deadline = time.monotonic() + self.timeout
        try:
            cwd = Path.cwd()
            with tempfile.TemporaryDirectory(prefix="nilnotebook-") as directory:
                module = Path(directory) / "cell.nil"
                if language == "nil":
                    module.write_text(source, encoding="utf-8")
                else:
                    compiler = _tool("nilcompiler", self.sdk)
                    unit = module.with_suffix("." + language)
                    blocks = self._definitions[language].copy()
                    if live:
                        cells = [*self._history[language], source]
                        source = _live_source(language, blocks, cells)
                    elif not program:
                        header, entry, end = _WRAPPERS[language]
                        if define is not None:
                            blocks[define] = source
                            source = ""
                        source = "\n".join((header, *blocks.values(), entry, source, end, ""))
                    unit.write_text(source, encoding="utf-8")
                    _execute([str(compiler), "-q", "--no-bundle", "--sdk-path",
                              str(self.sdk or compiler.parent), "-I", str(cwd),
                              "-o", str(module), str(unit)], cwd, deadline)
                    if define is not None:
                        _validate_definitions(module)
                        if blocks != self._definitions[language] and self._history[language]:
                            self._close(language)
                            print(f"Definitions changed. Cleared {language} live values.",
                                  file=sys.stderr)
                        self._definitions[language] = blocks
                        return ""
                interpreter = _tool("nilinterpreter", self.sdk)
                if live:
                    return self._run_live(language, cwd, module, interpreter, cells, args or [], deadline)
                command = [str(interpreter), "--no-ai", "--strict-bounds", str(module)]
                if args:
                    command.extend(["--", *args])
                # Keep automatically generated crash reports beside the
                # transient bytecode. Honor explicit diagnostic preferences.
                env = os.environ.copy()
                if "NIL_CRASH_REPORT" not in env:
                    env.setdefault("NIL_CRASH_DIR", directory)
                return _execute(command, cwd, deadline, env=env)
        except OSError as exc:
            raise CellError(f"NIL cell I/O failed: {exc}") from exc
