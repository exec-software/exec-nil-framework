#!/usr/bin/env python3
"""The terminal routes, driven on a real pseudo-terminal and on a pipe.

nil.std.io's console is line-oriented, so nothing that draws was expressible
through it: a program could not read a key before Return was pressed and could
not measure the window it wrote into. tests/matrix/io/terminal.matrix exercises
what was added to remove that limit, and this drives it twice.

On a pseudo-terminal of a known size with known keys typed into it, every line
of the fixture's output is a measurement, and three of them cannot be faked:
the window size is the one this harness set, the byte values are the keys this
harness typed, and the stream carries nothing but the fixture's own lines --
which is the only way to see that echo was actually turned off.

On a pipe, every line is a refusal, and the refusals are the contract. A window
that cannot be measured must say so rather than answering 80 by 24, and a read
in line mode must be refused rather than taking bytes out from under
console.read_line.

POSIX only, by the same boundary as the intrinsics themselves.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import pty
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/matrix/io/terminal.matrix"

# Set on the pseudo-terminal, and deliberately not 80 by 24: a default that
# happened to match a guess would not show the measurement was taken.
WINDOW_COLUMNS = 100
WINDOW_ROWS = 24

# One letter and one arrow. The arrow is the case that matters -- it is three
# bytes for a single key press, so a reader that counts characters sees a key
# that was never pressed.
TYPED = b"a\x1b[A"
TYPED_BYTES = "97 27 91 65"

EXPECTED_ON_TERMINAL = [
    f"columns: {WINDOW_COLUMNS}",
    f"rows: {WINDOW_ROWS}",
    "raw: taken",
    "second take: refused",
    f"bytes: {TYPED_BYTES}",
    "raw: given back",
    "read in line mode: refused",
]

EXPECTED_ON_PIPE = [
    "columns: refused",
    "rows: refused",
    "raw: refused",
    "read in line mode: refused",
]

READ_DEADLINE_SECONDS = 20


def build(compiler: str, nilstd: str, into: Path) -> Path:
    """Compile the fixture to a bundled executable."""
    program = into / "terminal-fixture"
    completed = subprocess.run(
        [compiler, "-I", nilstd, "-o", str(program), str(FIXTURE)],
        capture_output=True, text=True, timeout=300)
    if completed.returncode != 0:
        raise AssertionError("the fixture did not compile:\n" + completed.stdout + completed.stderr)
    if not program.exists():
        raise AssertionError("the compiler reported success and produced no program")
    return program


def run_on_pipe(program: Path) -> list[str]:
    completed = subprocess.run([str(program)], capture_output=True, text=True, timeout=120)
    if completed.returncode != 0:
        raise AssertionError(f"the fixture exited {completed.returncode} on a pipe:\n{completed.stderr}")
    return completed.stdout.splitlines()


def run_on_terminal(program: Path) -> str:
    """Run the fixture on a pseudo-terminal, type into it, and read it back."""
    child, controller = pty.fork()
    if child == 0:
        # The child is the fixture. Nothing here may raise into the parent's
        # view, so a failed exec exits rather than unwinding.
        try:
            os.execv(str(program), [str(program)])
        finally:
            os._exit(127)

    try:
        fcntl.ioctl(controller, termios.TIOCSWINSZ,
                    struct.pack("HHHH", WINDOW_ROWS, WINDOW_COLUMNS, 0, 0))

        # The fixture measures and takes the terminal before it reads. Typing
        # before it is in raw mode would leave the bytes in the line
        # discipline's buffer, which is a different thing being tested.
        time.sleep(0.5)
        os.write(controller, TYPED)

        # Read until the far side closes. On a pseudo-terminal that is the
        # child exiting, and on Linux it arrives as a read error rather than
        # as an empty read.
        produced = b""
        deadline = time.time() + READ_DEADLINE_SECONDS
        closed = False
        while time.time() < deadline and not closed:
            readable, _, _ = select.select([controller], [], [], 0.25)
            if not readable:
                continue
            try:
                chunk = os.read(controller, 4096)
            except OSError:
                closed = True
                break
            if not chunk:
                closed = True
                break
            produced += chunk

        if not closed:
            os.kill(child, 9)
            os.waitpid(child, 0)
            raise AssertionError("the fixture did not finish on a terminal within the deadline")

        _, status = os.waitpid(child, 0)
        if not os.WIFEXITED(status) or os.WEXITSTATUS(status) != 0:
            raise AssertionError(f"the fixture did not exit cleanly on a terminal: status {status}")
    finally:
        os.close(controller)

    return produced.decode(errors="replace")


def expect(observed: list[str], wanted: list[str], where: str) -> None:
    if observed != wanted:
        raise AssertionError(
            f"the terminal routes differ {where}\n  expected: {wanted}\n  observed: {observed}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--nilstd", required=True)
    args = parser.parse_args()

    if os.name != "posix":
        print("terminal routes: not POSIX, and the intrinsics refuse there by design")
        return 0

    with tempfile.TemporaryDirectory(prefix="nil-terminal-") as scratch:
        program = build(args.compiler, args.nilstd, Path(scratch))

        expect(run_on_pipe(program), EXPECTED_ON_PIPE, "on a pipe")

        produced = run_on_terminal(program)
        expect([line for line in produced.replace("\r\n", "\n").splitlines() if line],
               EXPECTED_ON_TERMINAL, "on a pseudo-terminal")

        # Echo off is not something the fixture can report about itself: it
        # would have to observe the absence of its own input. The whole stream
        # is the witness, and it must hold the fixture's lines and nothing
        # else. An echoed key is an extra byte even when every line still
        # reads correctly.
        wanted = "".join(line + "\r\n" for line in EXPECTED_ON_TERMINAL)
        if produced != wanted:
            raise AssertionError(
                "the terminal carried bytes the fixture did not write, so raw mode did not "
                f"suppress echo\n  expected: {wanted!r}\n  observed: {produced!r}")

    print("terminal routes: measured on a pseudo-terminal, refused on a pipe, echo suppressed")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as failure:
        print(f"error: {failure}", file=sys.stderr)
        sys.exit(1)
