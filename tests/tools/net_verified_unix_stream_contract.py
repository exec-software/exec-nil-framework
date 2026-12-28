#!/usr/bin/env python3
"""Exercise receipt-pinned Unix streams with private fake commands."""

import argparse
import array
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile


SOURCE = '''
book tests.verified_unix_stream

read everything from nil.std.core
read ProtectedUnixPeer from nil.std.net
read nil.std.net.socket
read nil.std.io
read nil.std.system.environment
read nil.std.text
read nil.std.threading

request receives connection as number, opcode as number returns boolean begin paragraph
    value frame is (nil.std.text::from-byte with 0) plus (nil.std.text::from-byte with opcode)
    value sent is nil.std.net::send-some with connection, frame, 0
    give sent.is-ok with nothing and (sent.unwrap with nothing) equals 2
end paragraph

receive-byte receives connection as number returns number begin paragraph
    repeat for trial from 0 to 200
        value taken is nil.std.net::receive with connection, 1
        when taken.is-error with nothing or (taken.unwrap with nothing) equals 0 then give -1 end when
        when (taken.unwrap with nothing) equals 1 then
            value received is (nil.std.net::received with nothing).unwrap with nothing
            give nil.std.text::byte-at with received, 0
        end when
        evaluate sleep-ms with 5
    end repeat
    give -1
end paragraph

receive-pipe-byte receives pipe as number returns number begin paragraph
    repeat for trial from 0 to 200
        value taken is nil.std.net::receive-output-pipe with pipe, 1
        when taken.is-error with nothing then give -2 end when
        when (taken.unwrap with nothing) equals 0 then give -1 end when
        when (taken.unwrap with nothing) equals 1 then
            value received is (nil.std.net::received with nothing).unwrap with nothing
            give nil.std.text::byte-at with received, 0
        end when
        evaluate sleep-ms with 5
    end repeat
    give -2
end paragraph

main returns number begin paragraph
    value path is (nil.std.system::get-environment-variable with "NIL_VERIFY_SOCKET_ROOT").unwrap with nothing
    value root is (nil.std.io::inspect-rooted-directory with path).unwrap with nothing
    value relative is "manager/private"
    value first is nil.std.net::inspect-protected-unix-peer with root.path, root.identity, relative
    when first.is-error with nothing then say (first.unwrap-error with nothing) give 1 end when
    value original is first.unwrap with nothing
    say "inspected"
    evaluate nil.std.io::read-line with nothing
    when (nil.std.net::connect-verified-unix-peer with root.path, root.identity, relative, original).is-ok with nothing then give 2 end when

    value peer is (nil.std.net::inspect-protected-unix-peer with root.path, root.identity, relative).unwrap with nothing
    value foreign is build ProtectedUnixPeer with pid being peer.pid, uid being (peer.uid plus 1),
        endpoint-identity being peer.endpoint-identity, endpoint-revision being peer.endpoint-revision
    when (nil.std.net::connect-verified-unix-peer with root.path, root.identity, relative, foreign).is-ok with nothing then give 3 end when
    value stale-pid is build ProtectedUnixPeer with pid being (peer.pid plus 1), uid being peer.uid,
        endpoint-identity being peer.endpoint-identity, endpoint-revision being peer.endpoint-revision
    when (nil.std.net::connect-verified-unix-peer with root.path, root.identity, relative, stale-pid).is-ok with nothing then give 4 end when
    value connected is nil.std.net::connect-verified-unix-peer with root.path, root.identity, relative, peer
    when connected.is-error with nothing then say (connected.unwrap-error with nothing) give 5 end when
    value stream is connected.unwrap with nothing
    when not (request with stream, 1) or (receive-byte with stream) does not equal 255 then give 6 end when
    when (nil.std.net::connect-verified-unix-peer with root.path, root.identity, relative, peer).is-ok with nothing then give 7 end when
    when not (request with stream, 2) or (receive-byte with stream) does not equal 128 then give 8 end when
    value opened is nil.std.net::open-verified-output-pipe with stream
    when opened.is-error with nothing then give 9 end when
    value pipe is opened.unwrap with nothing
    when ((nil.std.net::receive-output-pipe with pipe, 1).unwrap with nothing) does not equal -1 then give 12 end when
    value command is (nil.std.text::from-byte with 0) plus (nil.std.text::from-byte with 3)
    when ((nil.std.net::send-with-output-pipe with stream, pipe, command).unwrap with nothing) does not equal 2 then give 13 end when
    when (nil.std.net::send-with-output-pipe with stream, pipe, "duplicate").is-ok with nothing then give 14 end when
    when (receive-byte with stream) does not equal 0 then give 15 end when
    when (nil.std.net::close with stream).is-error with nothing or (nil.std.net::is-open with stream) then give 10 end when
    when (nil.std.net::send-some with stream, "closed", 0).is-ok with nothing then give 11 end when
    when (nil.std.net::open-verified-output-pipe with stream).is-ok with nothing then give 16 end when
    when (receive-pipe-byte with pipe) does not equal 255 or (receive-pipe-byte with pipe) does not equal 0
        or (receive-pipe-byte with pipe) does not equal -1 then give 17 end when
    when (nil.std.net::close-output-pipe with pipe).is-error with nothing or (nil.std.net::receive-output-pipe with pipe, 1).is-ok with nothing then
        give 18
    end when
    say "one authenticated stream"
    give 0
end paragraph
'''


def accept_connection(listener):
    accepted, _ = listener.accept()
    accepted.settimeout(3)
    return accepted


def expect_command(connection, opcode):
    framed = b"".join(connection.recv(1) for _ in range(2))
    assert framed == bytes((0, opcode)), framed


def exercise(compiler, interpreter, stdlib, room, binary):
    source, program = (room / name for name in ("fixture.matrix", "fixture.nil"))
    source.write_text(SOURCE, encoding="utf-8")
    flags = ["--emit-binary-nil"] if binary else []
    subprocess.run([compiler, "--quiet", "--no-bundle", *flags, "-I", stdlib, "-o", program, source], check=True, timeout=20)
    root = room / "private"
    root.mkdir(mode=0o700)
    manager = root / "manager"
    manager.mkdir(mode=0o755)
    endpoint = manager / "private"
    with socket.socket(socket.AF_UNIX) as listener, socket.socket(socket.AF_UNIX) as replacement:
        listener.bind(str(endpoint))
        listener.listen(8)
        listener.settimeout(3)
        endpoint.chmod(0o600)
        with subprocess.Popen([interpreter, "--no-ai", program], env=os.environ | {"NIL_VERIFY_SOCKET_ROOT": str(root)},
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as run:
            try:
                with accept_connection(listener) as probe:
                    assert probe.recv(1) == b""
                assert select.select([run.stdout], [], [], 3)[0] and run.stdout.readline() == "inspected\n"
                old_stamp = endpoint.stat()
                endpoint.chmod(0o660)
                assert endpoint.stat().st_ctime_ns != old_stamp.st_ctime_ns
                run.stdin.write("\n")
                run.stdin.flush()

                # One inspection and one wrong-PID connection close without sending bytes.
                for _ in range(2):
                    with accept_connection(listener) as probe:
                        assert probe.recv(1) == b""

                with accept_connection(listener) as verified:
                    expect_command(verified, 1)
                    endpoint.rename(manager / "retired")
                    replacement.bind(str(endpoint))
                    replacement.listen(8)
                    verified.sendall(b"\xff")
                    expect_command(verified, 2)
                    verified.sendall(b"\x80")
                    descriptors = array.array("i")
                    data, ancillary, flags, _ = verified.recvmsg(2, socket.CMSG_SPACE(descriptors.itemsize))
                    for level, kind, rights in ancillary:
                        if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                            descriptors.frombytes(rights)
                    try:
                        assert len(descriptors) == 1 and not flags & socket.MSG_CTRUNC
                        assert data + b"".join(verified.recv(1) for _ in range(2 - len(data))) == b"\x00\x03"
                        verified.sendall(b"\x00")
                        assert verified.recv(1) == b""
                        os.write(descriptors[0], b"\xff\x00")
                    finally:
                        for descriptor in descriptors:
                            os.close(descriptor)
                output, error = run.communicate(timeout=5)
                assert (run.returncode, output, error) == (0, "one authenticated stream\n", ""), (output, error)
                assert not select.select([listener, replacement], [], [], 0)[0]
            finally:
                if run.poll() is None:
                    run.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("compiler", "interpreter", "root"):
        parser.add_argument(f"--{name}", required=True, type=lambda path: Path(path).resolve(strict=True))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nil-peer-stream-") as temporary:
        for binary in (False, True):
            room = Path(temporary) / ("binary" if binary else "text")
            room.mkdir()
            exercise(args.compiler, args.interpreter, args.root / "nilstd/src", room, binary)
    print("Verified receipt-pinned, binary-safe Unix streams on both interpreter routes.")
