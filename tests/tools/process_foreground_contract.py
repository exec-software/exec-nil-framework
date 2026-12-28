#!/usr/bin/env python3
"""Check inherited standard streams, argument boundaries and foreground ownership."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from native_output_staging import bundle_output_path, linked_executable_path

HELPER = [sys.executable, "-I", "-S", "-B", Path(__file__).resolve()]


def child(case, *arguments):
    if case == "redirected":
        # Reading the actual pipe distinguishes inheritance from a closed stdin.
        print(json.dumps([sys.stdin.readline(), *arguments]))
        print("child diagnostic", file=sys.stderr)
        return 23
    if case == "signal":
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGTERM)
        raise AssertionError("SIGTERM did not terminate the child")
    if case == "terminal":
        # Check the group before reading so a background child cannot get
        # suspended by SIGTTIN and stall the test.
        group = os.getpgrp()
        if not os.isatty(0) or os.tcgetpgrp(0) != group or os.getpgid(os.getppid()) != group:
            raise AssertionError("child lost its parent's foreground terminal group")
        print(sys.stdin.readline(), end="")
        return 0
    raise ValueError(case)


def session(command):
    # Called only by a new session leader with our private slave as stdin.
    # This avoids running Python preexec callbacks inside a forked process.
    import fcntl
    import termios

    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    os.tcsetpgrp(0, os.getpgrp())
    os.execv(command[0], command)


def run(command, root, **options):
    result = subprocess.run(command, cwd=root, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=45, **options)
    if result.returncode:
        raise AssertionError((command, result.returncode, result.stdout[:500], result.stderr[:1000]))
    return result.stdout, result.stderr


def exercise(command, root):
    arguments = ["two words", "", 'a"b', "backslash \\", "*$&|;", ""]
    line = "from the parent\n"
    observed = run([*command, *HELPER, "--child", "redirected", *arguments], root, input=line)
    # A buffered parent line must reach the pipe before the child writes.
    expected = ("parent\n" + json.dumps([line, *arguments]) + "\nexit\n23\n", "child diagnostic\n")
    if observed != expected:
        raise AssertionError((command, "inherited streams or arguments", observed, expected))

    missing = root / "no such program"
    output, error = run([*command, missing], root, stdin=subprocess.DEVNULL)
    if error or not output.startswith(f"parent\nerror\nprocess.run_foreground: cannot start '{missing}'"):
        raise AssertionError((command, "missing program", output, error))
    invalid = run([*command, ""], root, stdin=subprocess.DEVNULL)
    if invalid != ("parent\nerror\nprocess.run_foreground: invalid program or argument\n", ""):
        raise AssertionError((command, "empty program", invalid))

    if os.name == "posix":
        observed = run([*command, *HELPER, "--child", "signal"], root, stdin=subprocess.DEVNULL)
        if observed != (f"parent\nexit\n{128 + signal.SIGTERM}\n", ""):
            raise AssertionError((command, "signal mapping", observed))

        controller, slave = os.openpty()
        try:
            os.write(controller, b"private terminal\n")
            observed = run([*HELPER, "--session", *command, *HELPER, "--child", "terminal"],
                           root, stdin=slave, start_new_session=True)
        finally:
            os.close(slave)
            os.close(controller)
        if observed != ("parent\nprivate terminal\nexit\n0\n", ""):
            raise AssertionError((command, "foreground terminal", observed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for tool in ("compiler", "interpreter", "assembler", "linker", "runtime", "nilstd"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    base = [args.compiler, "--quiet", "--no-stdlib", "--sdk-path", args.nilstd]
    with tempfile.TemporaryDirectory(prefix="nil foreground ") as directory:
        root = Path(directory)
        for lang in ("ny", "matrix"):
            source = HERE / ("process_foreground." + lang)
            nil = root / (lang + ".nil")
            flags = ["--emit-binary-nil"] if lang == "matrix" else []
            run([*base, "--no-bundle", *flags, "-o", nil, source], root)
            exercise([args.interpreter, "--strict-bounds", "--no-ai", nil, "--"], root)
            bundle = root / (lang + "-bundle")
            run([*base, *flags, "-o", bundle, source], root)
            exercise([bundle_output_path(bundle), "--strict-bounds", "--no-ai", "--"], root)
            if args.llvm == "ON":
                native = root / (lang + "-native")
                run([*base, "--native", "-o", native, source], root)
                exercise([linked_executable_path(native)], root)
                obj = root / (lang + (".obj" if os.name == "nt" else ".o"))
                linked = root / (lang + "-linked")
                run([args.assembler, "-o", obj, nil], root)
                run([args.linker, "--runtime", args.runtime, "-o", linked, obj], root)
                exercise([linked_executable_path(linked)], root)
                exercise([*base, "--native", "--jit", "-o", root / (lang + "-jit"), source, "--"], root)
            routes = "VM + bundled + native + linked + JIT" if args.llvm == "ON" else "VM + bundled"
            print(lang, "foreground execution passed", routes)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        sys.exit(child(*sys.argv[2:]))
    if sys.argv[1:2] == ["--session"]:
        session(sys.argv[2:])
    main()
