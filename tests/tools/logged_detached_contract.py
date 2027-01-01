from argparse import ArgumentParser
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch


def identity(path):
    entry = path.stat()
    return f"{entry.st_dev}:{entry.st_ino}"


def until(condition, description, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if value := condition():
            return value
        time.sleep(0.02)
    raise AssertionError(description)


def live(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1][0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        # A process can disappear before open (ENOENT) or during read (ESRCH).
        return False


def verify_process_probe():
    for failure in (FileNotFoundError, ProcessLookupError):
        with patch.object(Path, "read_text", side_effect=failure):
            assert not live(os.getpid())
    with patch.object(Path, "read_text", side_effect=PermissionError):
        try:
            live(os.getpid())
        except PermissionError:
            pass
        else:
            raise AssertionError("an unreadable process was reported as gone")


def fixture(workspace):
    tool = workspace / "direct tool"
    tool.write_text(
        f"#!{sys.executable}\n"
        "import json, os, signal, sys, time, warnings\n"
        "from pathlib import Path\n"
        # This fixture's stderr is one of the two streams the test reads back
        # out of the log, so anything the interpreter prints there is log
        # content the launcher never wrote. Forking is the point of several of
        # these modes and CPython warns about fork() in a multi-threaded
        # interpreter, which is why this only ever failed under the full
        # suite: whether there are other threads depends on how the
        # interpreter was started. Silencing warnings for the whole fixture
        # covers every fork site rather than the one that happened to be
        # noticed, because the stream is a payload and not a diagnostic
        # channel.
        "warnings.simplefilter('ignore')\n"
        "mode, payload = sys.argv[1:]\n"
        "assert not os.read(0, 1) and os.getsid(0) == os.getpid()\n"
        "assert {key: value for key, value in os.environ.items() if key != 'LC_CTYPE'} == {'NIL_FIXTURE': 'literal value'}\n"
        "os.write(1, b'first from stdout\\n')\n"
        "os.write(2, b'next from stderr\\n')\n"
        "if mode == 'maximum-watch': sys.exit(0)\n"
        "if mode == 'exit': sys.exit(17)\n"
        "if mode == 'signal': os.kill(os.getpid(), signal.SIGUSR1)\n"
        "child = 0\n"
        "if mode in ('cancel', 'abandon', 'expire', 'early-descendant'):\n"
        "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "    child = os.fork()\n"
        "    if child == 0:\n"
        "        time.sleep(5 if mode == 'early-descendant' else 80)\n"
        "        sys.exit(29)\n"
        "if mode == 'cancel':\n"
        "    if os.fork() == 0:\n"
        "        os.setpgid(0, 0)\n"
        "        Path('other-group-ready').touch()\n"
        "        time.sleep(.8)\n"
        "        Path('other-group-finished').touch()\n"
        "        sys.exit(0)\n"
        "    while not Path('other-group-ready').is_file(): time.sleep(.01)\n"
        # The VM can terminate an abandoned child as soon as ready appears.
        # Publish the complete PID record before making that signal visible.
        "pending = Path('ready.pending')\n"
        "pending.write_text(json.dumps(dict(pid=os.getpid(), child=child, payload=payload)))\n"
        "pending.replace('ready')\n"
        "if mode == 'early-descendant': sys.exit(19)\n"
        "deadline = time.monotonic() + (80 if mode == 'expire' else 8)\n"
        "while time.monotonic() < deadline and not Path('release').exists(): time.sleep(.02)\n"
        "if Path('release').exists():\n"
        "    os.write(1, b'after the interpreter\\n')\n"
        "    Path('finished').touch()\n",
        encoding="utf-8",
    )
    tool.chmod(0o700)
    return tool


def verify(interpreter, compiled, workspace, *, check_expiry):
    log_root = workspace.parent / "private logs"
    log_root.mkdir(mode=0o700)
    tool = fixture(workspace)
    ready = workspace / "ready"
    literal = "one argument λ ; $()"
    original_identity = identity(workspace)
    log_identity = identity(log_root)

    def command(mode, name, executable=tool, root=workspace, root_id=original_identity,
                log_dir=log_root, log_id=log_identity):
        return [interpreter, "--no-ai", str(compiled), "--", str(root), root_id, str(executable),
                str(log_dir), log_id, name, mode, literal]

    def invoke(*arguments, **options):
        return subprocess.run(
            command(*arguments, **options),
            env=os.environ | {"NIL_FIXTURE_PARENT_SECRET": "must be absent"}, capture_output=True,
            timeout=9,
        )

    settled_log = b"first from stdout\nnext from stderr\n"

    def settled(mode, fields):
        reply = invoke(mode, mode + ".log")
        assert reply.returncode == 0 and not reply.stderr, reply
        pid, *state = reply.stdout.splitlines()
        assert state == fields, reply
        log = log_root / (mode + ".log")
        # The log holds exactly what the child wrote to its two streams, so
        # this is a direct comparison and not a wait: measured under the full
        # suite the content is already correct when the launcher returns.
        assert log.read_bytes() == settled_log, (mode, log.read_bytes())
        assert stat.S_IMODE(log.stat().st_mode) == 0o600
        return int(pid)

    # Final names and directory identities cannot be supplied by links or replaced paths.
    outside = workspace.parent / "outside"
    outside.write_text("keep")
    (log_root / "linked").symlink_to(outside)
    (log_root / "already.log").write_text("unchanged")
    symlink_root = workspace.parent / "log link"
    symlink_root.symlink_to(log_root, target_is_directory=True)
    public_root = workspace.parent / "shared logs"
    public_root.mkdir(mode=0o755)
    public_root.chmod(0o755)  # A restrictive umask would make this rejection fixture private.
    stale_root = workspace.parent / "replaced logs"
    stale_root.mkdir(mode=0o700)
    before = identity(stale_root)
    stale_root.rename(workspace.parent / "original logs")
    stale_root.mkdir(mode=0o700)
    refused = (
        ("nested/log", {}, b"single relative filename"), ("../outside", {}, b"single relative filename"),
        ("linked", {}, b"already exists"), ("already.log", {}, b"already exists"),
        ("alternate", {"log_dir": symlink_root}, b"cannot open root"),
        ("alternate", {"log_dir": stale_root, "log_id": before}, b"root identity changed"),
        ("alternate", {"log_dir": public_root, "log_id": identity(public_root)}, b"privately owned"),
        ("wrong-cwd", {"root_id": "0:0"}, b"root identity changed"),
        ("failed-spawn", {"executable": workspace / "absent"}, b"could not launch executable"),
    )
    for name, options, error in refused:
        reply = invoke("never run", name, **options)
        if b"requires Linux with glibc" in reply.stdout or b"requires O_TMPFILE" in reply.stdout:
            return 77
        assert reply.returncode == 1 and error in reply.stdout, reply
    assert not ready.exists() and not list(stale_root.iterdir()) and not list(public_root.iterdir())
    assert set(path.name for path in log_root.iterdir()) == {"linked", "already.log"}
    assert outside.read_text() == "keep" and (log_root / "already.log").read_text() == "unchanged"
    for mode, error in (("invalid-env", b"duplicate"), ("invalid-watch-low", b"250 and 60000"),
                        ("invalid-watch-high", b"250 and 60000")):
        reply = invoke(mode, mode + ".log")
        assert reply.returncode == 1 and error in reply.stdout, reply
    assert not ready.exists()

    assert not live(settled("exit", [b"0", b"17", b"0", b"0"]))
    assert not live(settled("maximum-watch", [b"0", b"0", b"0", b"0"]))
    assert not live(settled("signal", [b"0", b"-1", str(signal.SIGUSR1.value).encode(), b"0"]))
    killed = [b"0", b"-1", str(signal.SIGKILL.value).encode(), b"1"]
    for mode, state in (("early-descendant", [b"0", b"19", b"0", b"0"]), ("cancel", killed)):
        pid = settled(mode, state)
        marker = json.loads(ready.read_text())
        assert marker["pid"] == pid and marker["payload"] == literal and marker["child"] > 0
        until(lambda: not live(pid) and not live(marker["child"]), "the unclaimed group survived termination")
        ready.unlink()
    until((workspace / "other-group-finished").is_file, "cancellation signaled a different group")

    abandoned = invoke("abandon", "abandon.log")
    assert abandoned.returncode == 0 and not abandoned.stderr, abandoned
    marker = json.loads(ready.read_text())
    assert marker["pid"] == int(abandoned.stdout) and marker["payload"] == literal and marker["child"] > 0
    until(lambda: not live(marker["pid"]) and not live(marker["child"]), "the discarded group survived")
    ready.unlink()

    if check_expiry:
        with subprocess.Popen(command("expire", "expire.log"), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as vm:
            try:
                until(ready.is_file, "startup child did not write its expiry marker")
                marker = json.loads(ready.read_text())
                assert live(marker["pid"]) and live(marker["child"])
                until(lambda: not live(marker["pid"]) and not live(marker["child"]),
                      "the unpolled startup lease did not expire", timeout=65)
                assert vm.poll() is None, "VM teardown may have stopped the child"
                output, errors = vm.communicate(timeout=15)
                assert (vm.returncode, output, errors) == (0, f'{marker["pid"]}\n'.encode(), b"")
            finally:
                if vm.poll() is None:
                    vm.kill()
        ready.unlink()

    # Exiting after a running result leaves the child alive with the ordinary
    # descriptor and its pinned working directory, even after both are moved.
    before = time.monotonic()
    claimed = invoke("claim", "claimed.log")
    assert claimed.returncode == 0 and not claimed.stderr, claimed
    assert time.monotonic() - before >= .24, "claim returned before the startup window"
    pid, *state = claimed.stdout.splitlines()
    assert state == [b"1", b"-1", b"0", b"0"] and live(int(pid)), claimed
    assert json.loads(ready.read_text()) == {"pid": int(pid), "child": 0, "payload": literal}
    moved_workspace = workspace.rename(workspace.parent / "moved workspace")
    moved_log = (log_root / "claimed.log").rename(log_root / "moved.log")
    (log_root / "claimed.log").symlink_to(outside)
    (moved_workspace / "release").touch()
    until((moved_workspace / "finished").is_file, "claimed process did not finish after exit")
    assert moved_log.read_bytes() == b"first from stdout\nnext from stderr\nafter the interpreter\n"
    assert outside.read_text() == "keep"
    return 0


def main():
    parser = ArgumentParser()
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--interpreter", required=True)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--check-expiry", action="store_true")
    args = parser.parse_args()
    verify_process_probe()
    variants = [("textual", []), ("binary", ["--emit-binary-nil"])]
    for representation, flags in variants[:1] if args.check_expiry else variants:
        with TemporaryDirectory(prefix="nil-logged-detached-") as directory:
            root = Path(directory).resolve()
            workspace = root / "synthetic workspace"
            workspace.mkdir()
            compiled = root / (representation + ".nil")
            subprocess.run([args.compiler, "--quiet", "--no-bundle", *flags,
                            str(args.root / "tests/process/logged_detached.matrix"),
                            "-I", str(args.root / "nilstd/src"), "-o", str(compiled)], check=True, timeout=20)
            result = verify(args.interpreter, compiled, workspace, check_expiry=args.check_expiry)
            if result:
                return result
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
