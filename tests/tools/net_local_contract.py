#!/usr/bin/env python3
"""Connect a real Unix client to a verified, interpreter-owned socket."""

import argparse
import os
from pathlib import Path
import socket
import stat
import subprocess
import tempfile
import time


SOURCE = '''
book tests.private_unix

read everything from nil.std.core
read nil.std.io
read nil.std.net
read nil.std.system.environment
read nil.std.threading

main returns number begin paragraph
    value path is (nil.std.system::get_environment_variable with "SOCKET_FIXTURE").unwrap with nothing
    value directory is (nil.std.io::inspect_rooted_directory with path).unwrap with nothing
    value root is directory.path
    value identity is directory.identity
    value expected-pid is (nil.std.system::get_environment_variable with "SOCKET_PEER_PID").unwrap with nothing
    value expected-uid is (nil.std.system::get_environment_variable with "SOCKET_PEER_UID").unwrap with nothing
    value expected-endpoint is (nil.std.system::get_environment_variable with "SOCKET_PEER_ENDPOINT").unwrap with nothing
    when (nil.std.net::inspect_protected_unix_peer with root, "incorrect", "nested/peer.sock").is-ok with nothing
        or (nil.std.net::inspect_protected_unix_peer with root, identity, "../nested/peer.sock").is-ok with nothing
        or (nil.std.net::inspect_protected_unix_peer with root, identity, "untrusted/peer.sock").is-ok with nothing
        or (nil.std.net::inspect_protected_unix_peer with root, identity, "alias/peer.sock").is-ok with nothing then give 16 end when
    value probed is nil.std.net::inspect_protected_unix_peer with root, identity, "nested/peer.sock"
    when probed.is-error with nothing then say (probed.unwrap-error with nothing) give 17 end when
    value peer is probed.unwrap with nothing
    when (Convert.i64-to-text with peer.pid) does not equal expected-pid
        or (Convert.i64-to-text with peer.uid) does not equal expected-uid
        or peer.endpoint-identity does not equal expected-endpoint then give 18 end when
    when (nil.std.net::listen_private_unix with root, "incorrect", "serve.sock", 8).is-ok with nothing then give 1 end when
    when (nil.std.net::listen_private_unix with root, identity, "../serve.sock", 8).is-ok with nothing then give 2 end when
    when (nil.std.net::listen_private_unix with root, identity, "occupied.sock", 8).is-ok with nothing then give 3 end when
    when (nil.std.net::listen_private_unix with root, identity, "link.sock", 8).is-ok with nothing then give 4 end when
    when (nil.std.net::connect_private_unix with root, "incorrect", "missing.sock").is-ok with nothing then give 8 end when
    when (nil.std.net::connect_private_unix with root, identity, "../missing.sock").is-ok with nothing then give 9 end when
    when (nil.std.net::connect_private_unix with root, identity, "occupied.sock").is-ok with nothing then give 10 end when
    when (nil.std.net::connect_private_unix with root, identity, "link.sock").is-ok with nothing then give 11 end when
    value own-listener is (nil.std.net::listen_private_unix with root, identity, "local.sock", 8).unwrap with nothing
    value own-opened is nil.std.net::connect_private_unix with root, identity, "local.sock"
    when own-opened.is-error with nothing then say (own-opened.unwrap-error with nothing) give 12 end when
    value own-client is own-opened.unwrap with nothing
    value accepted is (nil.std.net::accept with own-listener).unwrap with nothing
    when accepted equals 0 then give 13 end when
    evaluate nil.std.net::set_timeout with accepted, 1000
    evaluate nil.std.net::write with own-client, "local check"
    value own-packet is (nil.std.net::read with accepted, 32).unwrap with nothing
    when own-packet does not equal "local check" then give 14 end when
    evaluate nil.std.net::close with accepted
    evaluate nil.std.net::close with own-client
    evaluate nil.std.net::close with own-listener
    when (nil.std.net::connect_private_unix with root, identity, "local.sock").is-ok with nothing then give 15 end when
    value opened is nil.std.net::listen_private_unix with root, identity, "serve.sock", 8
    when opened.is-error with nothing then say (opened.unwrap-error with nothing) give 5 end when
    value listener is opened.unwrap with nothing
    when (nil.std.net::listen_private_unix with root, identity, "serve.sock", 8).is-ok with nothing then give 6 end when
    variable client as number is 0
    repeat for check-index from 0 to 250
        set client to (nil.std.net::accept with listener).unwrap with nothing
        when client is greater than 0 then stop repeating end when
        evaluate sleep-ms with 20
    end repeat
    when client equals 0 then give 7 end when
    evaluate nil.std.net::set_timeout with client, 1000
    value request is (nil.std.net::read with client, 64).unwrap with nothing
    evaluate nil.std.net::write with client, request plus ":done"
    evaluate nil.std.net::close with client
    give 0
end paragraph
'''


def exercise(compiler, interpreter, stdlib, output, binary):
    source = output / "fixture.matrix"
    source.write_text(SOURCE, encoding="utf-8")
    artifact = output / "fixture.nil"
    route = ["--emit-binary-nil"] if binary else []
    subprocess.run([compiler, "--quiet", "--no-bundle", *route, "-I", stdlib, "-o", artifact, source], check=True, timeout=30)
    runtime = output / "private"
    runtime.mkdir(mode=0o700)
    (runtime / "occupied.sock").write_bytes(b"keep")
    (runtime / "link.sock").symlink_to("occupied.sock")
    endpoint = runtime / "serve.sock"
    nested = runtime / "nested"
    nested.mkdir(mode=0o755)
    (runtime / "alias").symlink_to(nested, target_is_directory=True)
    untrusted = runtime / "untrusted"
    untrusted.mkdir()
    untrusted.chmod(0o777)
    with socket.socket(socket.AF_UNIX) as probe, socket.socket(socket.AF_UNIX) as writable:
        probe.bind(str(nested / "peer.sock"))
        probe.listen()
        probe.settimeout(5)
        writable.bind(str(untrusted / "peer.sock"))
        writable.listen()
        meta = (nested / "peer.sock").stat()
        env = os.environ | {
            "SOCKET_FIXTURE": str(runtime), "SOCKET_PEER_PID": str(os.getpid()), "SOCKET_PEER_UID": str(os.geteuid()),
            "SOCKET_PEER_ENDPOINT": f"{meta.st_dev}:{meta.st_ino}",
        }
        check_listener(interpreter, artifact, env, probe, endpoint)
    assert not endpoint.exists()
    assert (runtime / "occupied.sock").read_bytes() == b"keep" and (runtime / "link.sock").is_symlink()


def check_listener(interpreter, artifact, env, probe, endpoint):
    with subprocess.Popen([interpreter, artifact], env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as service:
        try:
            connection, _ = probe.accept()
            with connection:
                connection.settimeout(2)
                assert connection.recv(8) == b""
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and not endpoint.exists() and service.poll() is None:
                time.sleep(0.025)
            assert endpoint.exists(), service.communicate(timeout=5)
            info = endpoint.stat()
            assert stat.S_ISSOCK(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600, info
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(4)
                connection.connect(str(endpoint))
                connection.sendall(b"state")
                with connection.makefile("rb") as stream:
                    assert stream.read(64) == b"state:done"
            assert service.wait(timeout=5) == 0, service.stdout.read()
        finally:
            if service.poll() is None:
                service.kill()
                service.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="nil-private-unix-") as temporary:
        for binary in (False, True):
            output = Path(temporary) / ("binary" if binary else "text")
            output.mkdir()
            exercise(options.compiler, options.interpreter, options.root / "nilstd/src", output, binary)
    print("Verified private Unix listeners and clients on both interpreter routes.")


if __name__ == "__main__":
    main()
