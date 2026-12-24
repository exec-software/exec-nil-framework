"""Exercise NIL's Secret Service keyring in an owned D-Bus desktop session."""
import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

SERVICE = "org.freedesktop.secrets"
SERVICE_PATH = "/org/freedesktop/secrets"
COLLECTION = "/org/freedesktop/secrets/collection/login"

# Fixture credentials travel through stdin or the test NIL program, never argv.
FIXTURE_PASSWORD = b"nil-disposable-keyring-password"
FIXTURE_MARKERS = (b"fixture-secret-first", b"fixture-secret-replacement", FIXTURE_PASSWORD)


def run(arguments, *, check=True, **kwargs):
    return subprocess.run(arguments, check=check, capture_output=True, timeout=12, **kwargs)


def dbus_call(destination, path, method, *arguments, check=True):
    return run(["gdbus", "call", "--session", "--dest", destination, "--object-path",
                path, "--method", method, *arguments], check=check)


def witness_no_secrets(output):
    assert not any(marker in output for marker in FIXTURE_MARKERS), "Keyring leaked fixture text"


def interpreter_check(interpreter, artifact, mode):
    observed = run([interpreter, "--no-ai", str(artifact), "--", mode], check=False)
    witness_no_secrets(observed.stdout + observed.stderr)
    assert observed.returncode == 0, (mode, observed.returncode, observed.stdout, observed.stderr)
    assert not observed.stdout and not observed.stderr, (mode, observed.stdout, observed.stderr)


def start_collection(daemon, control):
    for _ in range(75):
        if (control / "control").is_socket():
            break
        time.sleep(0.035)
    else:
        raise AssertionError("Disposable keyring failed to open its PAM control socket")
    started = run([daemon, "--start", "--components=secrets", "--control-directory", str(control)])
    witness_no_secrets(started.stdout + started.stderr)
    ready = "org.freedesktop.DBus.GetNameOwner"
    for _ in range(75):
        reply = dbus_call("org.freedesktop.DBus", "/org/freedesktop/DBus", ready, SERVICE, check=False)
        if reply.returncode == 0:
            break
        time.sleep(0.035)
    else:
        raise AssertionError("Disposable keyring failed to register with its test session bus")

    alias = dbus_call(SERVICE, SERVICE_PATH, "org.freedesktop.Secret.Service.ReadAlias", "default")
    assert COLLECTION.encode() in alias.stdout, alias.stdout
    locked = dbus_call(SERVICE, COLLECTION, "org.freedesktop.DBus.Properties.Get",
                       "org.freedesktop.Secret.Collection", "Locked")
    assert b"false" in locked.stdout, locked.stdout


def inner(args):
    directory = args.workspace
    source = args.root / "tests" / "matrix" / "io" / "keyring.matrix"
    artifacts = []
    for binary in (False, True):
        artifact = directory / ("keyring-binary.nil" if binary else "keyring-text.nil")
        run([args.compiler, "--quiet", "--no-bundle", *(["--emit-binary-nil"] if binary else []),
             "-I", str(args.root / "nilstd" / "src"), "-o", str(artifact), str(source)])
        artifacts.append(artifact)
        interpreter_check(args.interpreter, artifact, "unavailable")

    control = directory / "owned-control"
    control.mkdir(mode=0o700)
    os.environ["GNOME_KEYRING_CONTROL"] = str(control)
    with tempfile.TemporaryFile() as logs:
        daemon = subprocess.Popen([args.daemon, "--foreground", "--login", "--components=secrets",
                                   "--control-directory", str(control)], stdin=subprocess.PIPE,
                                  stdout=logs, stderr=logs)
        try:
            daemon.stdin.write(FIXTURE_PASSWORD)
            daemon.stdin.close()
            start_collection(args.daemon, control)
            for artifact in artifacts:
                interpreter_check(args.interpreter, artifact, "exercise")
                interpreter_check(args.interpreter, artifact, "teardown")
                interpreter_check(args.interpreter, artifact, "remove")
            daemon.send_signal(signal.SIGSTOP)
            try:
                start = time.monotonic()
                interpreter_check(args.interpreter, artifacts[0], "timeout")
                assert time.monotonic() - start >= 4.8, "Operation stopped before the 5-second deadline"
                start = time.monotonic()
                interpreter_check(args.interpreter, artifacts[0], "teardown")
                assert time.monotonic() - start < 4, "VM teardown waited on the suspended daemon"
            finally:
                daemon.send_signal(signal.SIGCONT)
            locked = dbus_call(SERVICE, SERVICE_PATH, "org.freedesktop.Secret.Service.Lock",
                               f"['{COLLECTION}']")
            assert COLLECTION.encode() in locked.stdout, locked.stdout
            for artifact in artifacts:
                interpreter_check(args.interpreter, artifact, "unavailable")
        finally:
            if daemon.poll() is None:
                daemon.terminate()
                try:
                    daemon.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    daemon.kill()
                    daemon.wait(timeout=5)
            logs.seek(0)
            witness_no_secrets(logs.read())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--interpreter", required=True)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--dbus-run-session", required=True)
    parser.add_argument("--daemon", required=True)
    parser.add_argument("--workspace", type=Path)
    args = parser.parse_args()
    if args.workspace:
        inner(args)
        return

    with tempfile.TemporaryDirectory(prefix="nil-keyring-") as temporary:
        directory = Path(temporary)
        env = os.environ.copy()
        for name in ("HOME", "XDG_RUNTIME_DIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
            path = directory / name
            path.mkdir(mode=0o700)
            env[name] = str(path)
        for name in ("DBUS_SESSION_BUS_ADDRESS", "GNOME_KEYRING_CONTROL", "DISPLAY", "WAYLAND_DISPLAY"):
            env.pop(name, None)
        completed = subprocess.run(
            [args.dbus_run_session, "--", sys.executable, __file__, *sys.argv[1:],
             "--workspace", str(directory)], env=env, check=False, capture_output=True, timeout=75,
        )
        witness_no_secrets(completed.stdout + completed.stderr)
        assert completed.returncode == 0, completed.stderr.decode(errors="replace")
    print("Secret Service lookup, isolation, rotation, removal, restart persistence and locked/unavailable states passed on textual and binary NIL.")


if __name__ == "__main__":
    main()
