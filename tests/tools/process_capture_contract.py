#!/usr/bin/env python3
"""Run the public process capture API on strict VM and both native pipelines."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
# Tests also run as the isolated Python child (-I -S) in a private directory.
sys.path.insert(0, str(HERE))
from process_contract_support import assert_stopped, cleanup_process, process_alive, process_identity

sys.path.insert(0, str(HERE.parent))
from native_output_staging import linked_executable_path

CAP = 16 * 1024 * 1024


def child(case, *arguments):
    if case == "argv":
        sys.stdout.write(json.dumps(arguments))
        sys.stderr.write("diagnostic")
        return 23
    if case in ("nul-out", "nul-err"):
        os.write(1 if case == "nul-out" else 2, b"a\0b")
        return 0
    if case in ("1", "2"):
        # The surviving stream exceeds a pipe buffer on ordinary hosts.
        first = int(case)
        os.write(first, b"early")
        os.close(first)
        with os.fdopen(3 - first, "wb", closefd=False) as other:
            other.write(b"L" * 262144)
        return 0
    if case == "cap":
        for stream, head, tail in ((sys.stdout, b"A", b"B"), (sys.stderr, b"C", b"D")):
            stream.buffer.write(head + b"." * (CAP - 2) + tail + b"discard" * 32768)
            stream.buffer.flush()
        return 0
    if case == "inherited":
        # A process leader exiting successfully does not imply pipe EOF.
        # The child keeps its stdout open until the group or Job is stopped.
        subprocess.Popen([sys.executable, "-I", "-S", "-B", __file__, "--child",
                          "writer", arguments[0]], stdout=sys.stdout, stderr=sys.stderr)
        return 0
    if case in ("timeout", "writer"):
        Path(arguments[0]).write_text(json.dumps(process_identity(os.getpid())), encoding="utf-8")
        if case == "writer":
            time.sleep(10)
            return 0
        # Neither draining nor waiting alone reaches the one second deadline.
        # A fresh budget after EOF would incorrectly let this program finish.
        time.sleep(0.6)
        os.close(1)
        os.close(2)
        time.sleep(0.7)
        return 0
    raise ValueError(case)


def run(command, cwd, timeout=90):
    result = subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=timeout)
    if result.returncode or result.stderr:
        raise AssertionError((command, result.returncode, result.stdout[:500], result.stderr[:1000]))
    return result.stdout


def exercise(command, cwd, *, vm=False, smoke=False):
    helper = [sys.executable, "-I", "-S", "-B", Path(__file__).resolve(), "--child"]

    def check(mode, case, expected, *args):
        output = run([*command, mode, *helper, case, *args], cwd, 30)
        if output != expected:
            raise AssertionError((command, mode, case, len(output), output[:200], expected[:200]))

    args = ["two words", "", 'a"b', "trailing slash \\", "*$&|;"]
    for mode in ("run", "wait"):
        check(mode, "argv", "23\n" + json.dumps(args) + "\ndiagnostic\n", *args)
    if smoke:
        return
    check("negative", "argv", "process.run: timeout must be nonnegative\n")
    for case, expected in (("nul-out", "0\na\0b\n\n"), ("nul-err", "0\n\na\0b\n")):
        result = run([*command, "run", *helper, case], cwd, 30)
        valid = result == expected if vm else result.startswith("process.run: native text cannot represent NUL")
        if not valid:
            raise AssertionError((command, case, result[:200]))
    late = "L" * 262144
    check("run", "1", "0\nearly\n" + late + "\n")
    check("run", "2", "0\n" + late + "\nearly\n")
    check("cap", "cap", f"0\n{CAP}\n65\n66\n{CAP}\n67\n68\n")

    missing = cwd / "missing executable"
    error = run([*command, "run", missing], cwd, 10)
    if not error.startswith("process.run: could not start") or str(missing) not in error:
        raise AssertionError((command, "missing executable", error))

    for case in ("timeout", "inherited"):
        record = cwd / (case + ".json")
        try:
            check("timeout", case, f"process.run: '{sys.executable}' exceeded its 1000ms timeout\n",
                  record)
            identity = json.loads(record.read_text(encoding="utf-8"))
            if case == "timeout" and process_alive(identity):
                raise AssertionError((command, "timed-out child still running", identity))
            assert_stopped(identity)
        finally:
            if record.exists():
                identity = json.loads(record.read_text(encoding="utf-8"))
                if process_alive(identity):
                    cleanup_process(identity)
                record.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for tool in ("compiler", "interpreter", "assembler", "linker", "runtime", "nilstd"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    base = [args.compiler, "--quiet", "--no-stdlib", "--sdk-path", args.nilstd]
    with tempfile.TemporaryDirectory(prefix="nil process ") as directory:
        root = Path(directory)
        for lang in ("ny", "matrix"):
            source = HERE / ("process_capture." + lang)
            nil = root / (lang + ".nil")
            flags = ["--emit-binary-nil"] if lang == "matrix" else []
            run([*base, "--no-bundle", *flags, "-o", nil, source], root)
            exercise([args.interpreter, "--strict-bounds", "--no-ai", nil, "--"], root, vm=True)
            bundle = root / (lang + "-bundle")
            run([*base, "-o", bundle, source], root)
            exercise([linked_executable_path(bundle)], root, vm=True, smoke=True)
            if args.llvm == "ON":
                native = root / (lang + "-native")
                run([*base, "--native", "-o", native, source], root)
                exercise([linked_executable_path(native)], root)
                obj = root / (lang + (".obj" if os.name == "nt" else ".o"))
                linked = root / (lang + "-linked")
                run([args.assembler, "-o", obj, nil], root)
                run([args.linker, "--runtime", args.runtime, "-o", linked, obj], root)
                exercise([linked_executable_path(linked)], root)
                exercise([*base, "--native", "--jit", "-o", root / (lang + "-jit"), source, "--"],
                         root, smoke=True)
            print(lang, "process capture passed", "VM + bundle + native + linked + JIT" if args.llvm == "ON" else "VM + bundle")

        # The existing Linux fixture observes the exact moment the first pipe
        # closes using procfs, independently of pipe sizes and scheduling.
        if sys.platform == "linux" and Path("/proc/self/fd").is_dir() and shutil.which("python3"):
            order = root / "order.nil"
            run([*base, "--no-bundle", "-o", order, HERE / "process_pipe_order.matrix"], root)
            run([args.interpreter, "--strict-bounds", "--no-ai", order], root, 15)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        sys.exit(child(*sys.argv[2:]))
    main()
