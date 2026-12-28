#!/usr/bin/env python3
"""Exercise terminal measurements, raw input and restoration on a private PTY."""
from __future__ import annotations

import argparse
import fcntl
import os
import select
import struct
import subprocess
import tempfile
import termios
import time
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1] / "matrix/io/terminal.matrix"
WINDOW_COLUMNS, WINDOW_ROWS = 101, 37
READY = b"ready\r\n"
FAULT = b"terminal fixture fault"


def build(args, root):
    base = [args.compiler, "--quiet", "--no-stdlib", "--sdk-path", args.nilstd]
    nil, bundle, native = root / "terminal.nil", root / "bundle", root / "native"

    def compile_to(output, *flags):
        command = [*base, *flags, "-o", output, FIXTURE]
        subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL, check=True, timeout=60)

    compile_to(nil, "--no-bundle", "--emit-binary-nil")
    yield "VM", [args.interpreter, "--strict-bounds", "--no-ai", nil, "--"]
    compile_to(bundle)
    yield "bundle", [bundle, "--strict-bounds", "--no-ai", "--"]
    if args.llvm == "ON":
        compile_to(native, "--native")
        yield "native", [native]
        yield "JIT", [*base, "--native", "--jit", "-o", root / "jit", FIXTURE, "--"]


def measurements(input_tty, output_tty):
    return [f"input: {int(input_tty)}", f"output: {int(output_tty)}",
            f"columns: {WINDOW_COLUMNS if output_tty else 'refused'}",
            f"rows: {WINDOW_ROWS if output_tty else 'refused'}"]


def check_pipe(command, slave):
    # Redirect only output on the second pass so swapped descriptors cannot pass.
    for input_tty in (False, True):
        mode = "measure" if input_tty else "keys"
        expected = measurements(input_tty, False)
        if not input_tty:
            expected.extend(["invalid mode: refused", "raw: refused", "read in line mode: refused"])
        source = {"stdin": slave} if input_tty else {"input": b""}
        result = subprocess.run([*command, mode], capture_output=True, timeout=30,
                                start_new_session=True, **source)
        if result.returncode or result.stdout != ("\n".join(expected) + "\n").encode():
            raise AssertionError((command, mode, result.returncode, result.stdout, result.stderr))


def drive(child, master, slave, scenario):
    # Synchronize on a flushed line from raw mode. A fixed delay could send the
    # keys into the line discipline while a slower JIT is still compiling.
    # Ctrl-C must be delivered as a byte, followed by a three-byte arrow.
    payload = {"keys": b"\x03\x1b[A", "nul": b"\0"}.get(scenario, b"x")
    deadline = time.monotonic() + 30
    output = bytearray()
    sent = False
    while time.monotonic() < deadline:
        done = child.poll() is not None
        if not select.select([master], [], [], 0 if done else 0.05)[0]:
            if done:
                break
            continue
        output.extend(os.read(master, 4096))
        if not sent and READY in output:
            flags = termios.tcgetattr(slave)[3]
            if flags & (termios.ECHO | termios.ICANON):
                raise AssertionError("fixture did not enter non-echoing raw mode")
            if bool(flags & termios.ISIG) != (scenario != "keys"):
                raise AssertionError("terminal interrupt mode was not respected")
            if os.write(master, payload) != len(payload):
                raise AssertionError("incomplete PTY input")
            sent = True
    else:
        raise AssertionError(f"terminal deadline expired after {bytes(output)!r}")
    if not sent:
        raise AssertionError(f"fixture exited before requesting input: {bytes(output)!r}")
    return bytes(output)


def check_terminal(command, route, scenario):
    # Keep the slave open in the harness so we can inspect the exact attributes
    # after the program has exited. No test attaches to the caller's terminal.
    master, slave = os.openpty()
    try:
        fcntl.ioctl(slave, termios.TIOCSWINSZ,
                    struct.pack("HHHH", WINDOW_ROWS, WINDOW_COLUMNS, 0, 0))
        before = termios.tcgetattr(slave)
        if scenario == "keys":
            check_pipe(command, slave)
        with tempfile.TemporaryFile() as errors, subprocess.Popen(
                [*command, scenario], stdin=slave, stdout=slave, stderr=errors,
                start_new_session=True) as child:
            try:
                output = drive(child, master, slave, scenario)
            except AssertionError as failure:
                errors.seek(0)
                raise AssertionError((route, scenario, str(failure), errors.read(2048))) from failure
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
            errors.seek(0)
            diagnostic = errors.read()
        if termios.tcgetattr(slave) != before:
            raise AssertionError((route, scenario, "terminal attributes were not restored"))
    finally:
        os.close(slave)
        os.close(master)

    lines = measurements(True, True) + [
        "invalid mode: refused", "raw: taken", "second take: refused",
        "invalid timeout: refused", "timeout: empty", "ready"]
    if scenario == "keys":
        lines.extend(["bytes: 3 27 91 65", "raw: given back", "second return: 1",
                      "read in line mode: refused"])
    elif scenario == "nul":
        lines.append("terminal.read_available: native text cannot contain NUL"
                     if route in ("native", "JIT") else "bytes: 0")
    if scenario == "fault":
        if child.returncode <= 0 or FAULT not in diagnostic:
            raise AssertionError((route, scenario, child.returncode, diagnostic, output))
    elif child.returncode:
        raise AssertionError((route, scenario, child.returncode, diagnostic, output))
    # Byte-for-byte comparison also catches stray echo from the PTY.
    expected = ("\r\n".join(lines) + "\r\n").encode()
    if output != expected:
        raise AssertionError((route, scenario, expected, output, diagnostic))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for tool in ("compiler", "interpreter", "nilstd"):
        parser.add_argument("--" + tool, type=lambda value: Path(value).absolute(), required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nil-terminal-") as scratch:
        for route, command in build(args, Path(scratch)):
            for scenario in ("keys", "return", "fault", "nul"):
                check_terminal(command, route, scenario)
            print(route, "terminal measurements, input and restoration passed")


if __name__ == "__main__":
    main()
