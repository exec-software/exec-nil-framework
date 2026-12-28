from argparse import ArgumentParser
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import time


def detached_contract(workspace, command, identity):
    launcher = workspace / "detached tool"
    launcher.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, time\n"
        "from pathlib import Path\n"
        "payload = sys.argv[1]\n"
        "if payload == 'exit-success': sys.exit(0)\n"
        "if payload == 'exit-failure': sys.exit(7)\n"
        "record = dict(argv=sys.argv[1:], cwd=os.getcwd(), "
        "session=os.getsid(0) == os.getpid(), "
        "stdio=[os.readlink(f'/proc/self/fd/{fd}') for fd in range(3)], "
        "environment={k: v for k, v in os.environ.items() if k.startswith('NIL_CHILD_')})\n"
        "Path('child-record').write_text(json.dumps(record))\n"
        "deadline = time.monotonic() + 6\n"
        "while not Path('child-release').exists() and time.monotonic() < deadline:\n"
        "    time.sleep(0.02)\n"
        "if Path('child-release').exists(): Path('child-finished').touch()\n",
        encoding="utf-8",
    )
    launcher.chmod(0o700)
    environment = os.environ | {
        "NIL_CHILD_SECRET": "omitted",
        "NIL_CHILD_PREFIX_ONE": "omitted",
        "NIL_CHILD_PREFIX_TWO": "omitted",
        "NIL_CHILD_KEEP": "retained",
        "NIL_CHILD_SECRET_SUFFIX": "retained",
    }

    def invoke(payload, executable=launcher, root_identity=identity, omission="NIL_CHILD_SECRET"):
        return subprocess.run(
            command(executable, payload, "--detached", omission, root_identity),
            env=environment, capture_output=True, timeout=5,
        )

    for process, complaint in (
        (invoke("unexpected", root_identity="0:0"), b"root identity changed"),
        (invoke("unexpected", executable="detached tool"), b"must be an absolute path"),
        (invoke("unexpected", omission="NIL*UNSUPPORTED"), b"environment names or prefix patterns"),
    ):
        assert process.returncode == 1 and complaint in process.stdout, process
    for argument, expected in (("exit-success", b"accepted"), ("exit-failure", b"failed")):
        process = invoke(argument)
        assert process.returncode == 0 and process.stdout.splitlines()[-1] == expected, process
        assert not process.stderr, process

    marker = workspace / "child-record"
    release = workspace / "child-release"
    finished = workspace / "child-finished"
    literal = "  directory λ ; $(verbatim)\nsecond line"
    try:
        process = invoke(literal)
        assert (process.returncode, process.stdout, process.stderr) == (
            0, b"pending\naccepted\n", b"",
        ), process
        assert json.loads(marker.read_text()) == {
            "argv": [literal], "cwd": str(workspace), "session": True,
            "stdio": ["/dev/null"] * 3,
            "environment": {"NIL_CHILD_KEEP": "retained", "NIL_CHILD_SECRET_SUFFIX": "retained"},
        }
        assert not finished.exists()
        release.touch()
        deadline = time.monotonic() + 3
        while not finished.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert finished.exists(), "The detached child did not survive interpreter exit"
    finally:
        release.touch()
        for path in (marker, release, finished):
            path.unlink(missing_ok=True)


def background_contract(workspace, command, terminal=False):
    launcher = workspace / "background executable"
    io_check = ("assert all(os.isatty(fd) for fd in range(3)) and os.get_terminal_size() == (120, 30)\n"
                if terminal else "assert not any(os.isatty(fd) for fd in range(3)) and not os.read(0, 1)\n")
    launcher.write_text(
        f"#!{sys.executable}\n"
        "import os, signal, socket, sys, time\n"
        "from pathlib import Path\n"
        + io_check +
        "listener = socket.socket()\n"
        "listener.bind(('127.0.0.1', int(sys.argv[1])))\n"
        "listener.listen()\n"
        "Path('background.pid').write_text(str(os.getpid()))\n"
        "def stop(*args):\n"
        "    Path('background.stopped').touch()\n"
        "    sys.exit(12)\n"
        "signal.signal(signal.SIGTERM, stop)\n"
        "signal.signal(signal.SIGHUP, stop)\n"
        "os.write(1, b'trim this\\n' + b'x' * 9100)\n"
        "os.write(2, b'\\nlast from stderr\\n')\n"
        "while True: time.sleep(0.02)\n",
        encoding="utf-8",
    )
    launcher.chmod(0o700)
    with socket.socket() as foreign:
        foreign.bind(("127.0.0.1", 0))
        foreign.listen()
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            requested = reservation.getsockname()[1]
        running = subprocess.run(
            command(launcher, str(requested), "--terminal-listener" if terminal else "--background",
                    str(foreign.getsockname()[1])),
            capture_output=True, timeout=8,
        )
        assert running.returncode == 0 and not running.stderr, running
        marker = workspace / "background.pid"
        complete = workspace / "background.stopped"
        assert running.stdout.splitlines() == ([marker.read_bytes()] if not terminal else []) + [
            b"", b"", b"12", b"0", b"0", b"1", b"0",
        ], running
        assert complete.is_file(), "The supervised group did not receive its shutdown signal"
        marker.unlink()
        complete.unlink()


def owned_inspection_contract(workspace, invoke, identity):
    executable = Path(sys.executable).resolve()
    listen = (
        "import socket,sys,time\n"
        "s=socket.socket()\n"
        "s.bind((sys.argv[1],0))\n"
        "s.listen()\n"
        "print(s.getsockname()[1],flush=True)\n"
        "time.sleep(20)\n"
    )
    with subprocess.Popen(
        [executable, "-c", listen, "127.0.0.1", "local-ownership-fixture"],
        stdout=subprocess.PIPE,
    ) as child, subprocess.Popen(
        [executable, "-c", listen, "0.0.0.0", "local-ownership-fixture"],
        stdout=subprocess.PIPE,
    ) as wildcard:
        try:
            for server in (child, wildcard):
                assert select.select([server.stdout], [], [], 3)[0]
            port = child.stdout.readline().decode().strip()
            wildcard_port = wildcard.stdout.readline().decode().strip()
            sampled = invoke(executable, str(child.pid), "--owned-listener", port)
            assert (sampled.returncode, sampled.stdout, sampled.stderr) == (
                0, os.fsencode(executable) + b"\n", b"",
            ), sampled
            for pid, other_port in ((os.getpid(), port), (wildcard.pid, wildcard_port), (child.pid, wildcard_port)):
                refused = invoke(executable, str(pid), "--owned-listener", other_port)
                assert refused.returncode == 1, refused
        finally:
            child.terminate()
            wildcard.terminate()
    refused = invoke(executable, str(child.pid), "--owned-listener", port)
    assert refused.returncode == 1, refused

    owned = workspace / "owned-manifest"
    link = workspace / "manifest-link"
    payload = b"local-owned fixture\n"
    try:
        owned.write_bytes(payload)
        owned.chmod(0o644)
        captured = invoke(executable, owned.name, "--owned-file", "", identity)
        assert (captured.returncode, captured.stdout) == (0, hashlib.sha256(payload).hexdigest().encode() + b"\n"), captured
        owned.chmod(0o666)
        assert invoke(executable, owned.name, "--owned-file", "").returncode == 1
        owned.chmod(0o644)
        link.hardlink_to(owned)
        assert invoke(executable, owned.name, "--owned-file", "").returncode == 1
        link.unlink()
        link.symlink_to(owned)
        assert invoke(executable, link.name, "--owned-file", "").returncode == 1
        assert invoke(executable, owned.name, "--owned-file", "", "0:0").returncode == 1
    finally:
        link.unlink(missing_ok=True)
        owned.unlink(missing_ok=True)


def auxiliary_contract(workspace, command):
    auxiliary = workspace / "auxiliary directory"
    moved = workspace / "moved auxiliary directory"
    release = workspace / "auxiliary release"
    ready = workspace / "auxiliary ready"
    launcher = workspace / "auxiliary executable"
    auxiliary.mkdir()
    (auxiliary / "object").write_text("original directory")
    initial = auxiliary.stat()
    identity = f"{initial.st_dev}:{initial.st_ino}"
    launcher.write_text(
        "#!/bin/sh\n"
        ": > 'auxiliary ready'\n"
        "while [ ! -e 'auxiliary release' ]; do sleep 0.02; done\n"
        "exec /usr/bin/cat /proc/self/fd/3/object\n",
        encoding="utf-8",
    )
    launcher.chmod(0o700)
    arguments = command(launcher, str(auxiliary), "--auxiliary", identity)
    try:
        with subprocess.Popen(arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            try:
                deadline = time.monotonic() + 4
                while not ready.is_file() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                assert ready.is_file(), "The child never reached its read gate"
                auxiliary.rename(moved)
                auxiliary.mkdir()
                (auxiliary / "object").write_text("replacement directory")
                release.touch()
                remaining, errors = process.communicate(timeout=5)
                assert not errors and process.returncode == 0, (remaining, errors)
                assert remaining == b"original directory\n\n0\n0\n0\n0\n0\n", remaining
            finally:
                if process.poll() is None:
                    process.kill()
        refused = subprocess.run(arguments, capture_output=True, timeout=5)
        assert refused.returncode == 1 and b"root identity changed" in refused.stdout, refused
        ordinary = subprocess.run(command("/usr/bin/cat", "", "--", "/proc/self/fd/3/object"),
                                  capture_output=True, timeout=5)
        assert ordinary.returncode == 0 and ordinary.stdout.startswith(b"\n") and not ordinary.stderr, ordinary
        assert ordinary.stdout.splitlines()[-5:] == [b"1", b"0", b"0", b"0", b"0"], ordinary
    finally:
        release.unlink(missing_ok=True)
        ready.unlink(missing_ok=True)
        for directory in (auxiliary, moved):
            if directory.exists():
                shutil.rmtree(directory)
        launcher.unlink(missing_ok=True)


def main():
    parser = ArgumentParser()
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--interpreter", required=True)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    source = args.root / "tests/process/async.matrix"
    stdlib = args.root / "nilstd/src"
    printf = str(Path(shutil.which("printf")).resolve())
    cat = str(Path(shutil.which("cat")).resolve())

    with tempfile.TemporaryDirectory() as scratch:
        workspace = Path(scratch).resolve()
        stat = workspace.stat()
        identity = f"{stat.st_dev}:{stat.st_ino}"
        stream_tool = workspace / "stream tool"
        stream_tool.write_text("#!/bin/sh\nprintf live\nwhile [ ! -e release ]; do sleep 0.02; done\n"
                               "printf tail\nprintf warn >&2\nexit 7\n", encoding="utf-8")
        stream_tool.chmod(0o700)
        terminal_tool = workspace / "terminal tool"
        terminal_tool.write_text(
            "#!/bin/sh\n"
            "test -t 0 && test -t 1 && test -t 2 || exit 71\n"
            "test -r /dev/tty && test \"$TERM\" = xterm-256color || exit 72\n"
            "printf 'ready '\nstty size\nIFS= read -r line || exit 73\n"
            "stty size\nprintf 'got:%s\\n' \"$line\"\nprintf 'warning\\n' >&2\nexit 11\n",
            encoding="utf-8",
        )
        terminal_tool.chmod(0o700)
        timed_terminal = workspace / "explicit terminal tool"
        timed_terminal.write_text(
            "#!/bin/sh\n"
            "test -t 0 && test -t 1 && test -t 2 || exit 71\n"
            "test \"$NIL_WIRE_VALUE\" = 'literal = value' && test -z \"$NIL_WIRE_AMBIENT\" || exit 72\n"
            "test \"$TERM\" = xterm-256color && test \"$COLORTERM\" = truecolor || exit 73\n"
            "if [ \"$1\" = expire ]; then while :; do /usr/bin/sleep 0.05; done; fi\n"
            "trap 'printf hangup > forced-close-hangup' HUP\n"
            "printf 'live stdout\\n'\nprintf 'live stderr\\n' >&2\n"
            "IFS= read -r line || exit 74\n"
            "/usr/bin/stty size\nprintf 'got:%s\\n' \"$line\"\nexit 14\n",
            encoding="utf-8",
        )
        timed_terminal.chmod(0o700)
        duplex_tool = workspace / "duplex tool"
        duplex_tool.write_text(
            "#!/bin/sh\n"
            "if test -t 0 || test -t 1 || test -t 2; then exit 71; fi\n"
            "printf 'ready\\n'\nprintf 'warn' >&2\ncat\nexit 12\n",
            encoding="utf-8",
        )
        duplex_tool.chmod(0o700)
        tool_link = workspace / "tool-λ"
        tool_link.symlink_to(stream_tool)
        plain_file = workspace / "plain file"
        plain_file.touch(mode=0o600)
        fifo = workspace / "fifo"
        os.mkfifo(fifo, mode=0o700)
        release = workspace / "release"
        for representation, flags in (("textual", []), ("binary", ["--emit-binary-nil"])):
            artifact = workspace / f"{representation}.nil"
            subprocess.run(
                [args.compiler, "--quiet", "--no-bundle", *flags,
                 str(source), "-I", str(stdlib), "-o", str(artifact)],
                check=True,
                timeout=20,
            )

            def command(tool, payload, first, second, root_identity=identity):
                return [args.interpreter, "--no-ai", str(artifact), "--", str(workspace),
                        root_identity, str(tool), payload, first, second]

            def invoke(*arguments):
                return subprocess.run(command(*arguments), capture_output=True, timeout=8)

            literal = "one literal argument ; | $(noop)"
            rendered = invoke(printf, "", "%s", literal)
            if b"requires Linux with glibc" in rendered.stdout:
                return 77
            for path, spelling, expected_code in (
                (stream_tool, "", 0), (tool_link, "", 0), (plain_file, "", 1),
                (workspace, "", 1), (fifo, "", 1), (workspace / "missing", "", 1),
                ("", "", 1), (stream_tool, "nul", 1),
            ):
                inspected = invoke(path, "", "--is-executable", spelling)
                assert (inspected.returncode, inspected.stdout, inspected.stderr) == (expected_code, b"", b""), inspected
            expected = f"{literal}\n\n0\n0\n0\n0\n0\n".encode()
            assert (rendered.returncode, rendered.stdout, rendered.stderr) == (0, expected, b""), rendered
            received = invoke(cat, "stdin payload", "--", "-")
            assert (received.returncode, received.stdout, received.stderr) == (
                0, b"stdin payload\n\n0\n0\n0\n0\n0\n", b"",
            ), received
            refused = invoke(printf, "", "%s", "unexpected", "0:0")
            assert refused.returncode == 1 and b"root identity changed" in refused.stdout, refused
            terminal = invoke(terminal_tool, "line🧪", "--terminal", "")
            assert (terminal.returncode, terminal.stdout, terminal.stderr) == (
                0, "ready 35 100\r\nline🧪\r\n48 140\r\ngot:line🧪\r\nwarning\r\n\n\n11\n0\n0\n0\n0\n".encode(),
                b"",
            ), terminal
            for mode in ("interact", "expire", "force-close"):
                session = subprocess.run(command(timed_terminal, "line🧪", "--streaming-environment", mode),
                                         env=os.environ | {"NIL_WIRE_AMBIENT": "private parent fixture"},
                                         capture_output=True, timeout=8)
                assert session.returncode == 0 and not session.stderr, session
                if mode == "interact":
                    assert session.stdout.startswith(b"live stdout\r\nlive stderr\r\n"), session.stdout
                    assert b"48 140\r\n" in session.stdout and "got:line🧪\r\n".encode() in session.stdout
                    assert session.stdout.splitlines()[-5:] == [b"14", b"0", b"0", b"0", b"0"], session
                elif mode == "expire":
                    assert session.stdout.splitlines()[-3:] == [b"1", b"0", b"0"], session
                else:
                    assert session.stdout.splitlines()[-5:] == [b"137", b"9", b"0", b"1", b"0"], session
                    assert not (workspace / "forced-close-hangup").exists()
            duplex = invoke(duplex_tool, "line🧪", "--duplex", "")
            assert (duplex.returncode, duplex.stdout, duplex.stderr) == (
                0, "ready\nline🧪\n\nwarn\n12\n0\n0\n0\n0\n".encode(), b"",
            ), duplex

            with subprocess.Popen(command(stream_tool, "", "--stream", ""), stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) as process:
                try:
                    ready, _, _ = select.select([process.stdout], [], [], 4)
                    assert ready and process.stdout.readline() == b"out:live\n", "live output was not visible"
                    release.touch()
                    remaining, errors = process.communicate(timeout=8)
                    assert not errors and process.returncode == 0, (remaining, errors)
                    assert set(remaining.splitlines()[:2]) == {b"out:tail", b"err:warn"}, remaining
                    assert remaining.splitlines()[2:] == [b"livetail", b"warn", b"7", b"0", b"0", b"0", b"0"], remaining
                finally:
                    release.unlink(missing_ok=True)
                    if process.poll() is None:
                        process.kill()
            detached_contract(workspace, command, identity)
            background_contract(workspace, command)
            background_contract(workspace, command, terminal=True)
            owned_inspection_contract(workspace, invoke, identity)
            auxiliary_contract(workspace, command)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
