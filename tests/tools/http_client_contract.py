#!/usr/bin/env python3
"""nil.std.net.http_client, against a server that answers in every shape.

HTTP has several ways of saying how long a body is, and a client that handles
one of them works against one server and truncates against the next. This serves
all of them from one socket server -- declared length, chunked, ended by the
close, a status that is not 200, and a stream with waits in it -- and compares
the fixture's report against what each shape should have produced.

Written on raw sockets rather than http.server because two of the shapes cannot
be produced through it: a body ended only by the close, and a stream that pauses
between frames so the client has to come back for more.
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
FIXTURE = ROOT / "tests" / "matrix" / "net" / "http_client.matrix"

BODY = "a body of a known length"
PIECES = ["first ", "second ", "third"]
FRAMES = ["one ", "two ", "three"]

EXPECTED = [
    f"declared: 200 [{BODY}]",
    f"chunked: 200 [{''.join(PIECES)}]",
    f"until close: 200 [{BODY}]",
    'echo: 200 [a body with "quotes" in it]',
    "missing: 404 [no such thing]",
    "stream: 200",
    f"streamed [{''.join(FRAMES)}]",
    "came back empty at least once: true",
    "a closed port failed, as it should",
]


def serve(listener: socket.socket, stop: threading.Event) -> None:
    listener.settimeout(0.2)
    while not stop.is_set():
        try:
            connection, _ = listener.accept()
        except socket.timeout:
            continue
        except OSError:
            return
        threading.Thread(target=answer, args=(connection,), daemon=True).start()


def answer(connection: socket.socket) -> None:
    with connection:
        connection.settimeout(10)
        request = b""
        while b"\r\n\r\n" not in request:
            piece = connection.recv(65536)
            if not piece:
                return
            request += piece

        head, _, rest = request.partition(b"\r\n\r\n")
        lines = head.decode(errors="replace").split("\r\n")
        path = lines[0].split(" ")[1] if lines else "/"

        declared = 0
        for line in lines[1:]:
            if line.lower().startswith("content-length:"):
                declared = int(line.split(":", 1)[1].strip())
        while len(rest) < declared:
            piece = connection.recv(65536)
            if not piece:
                break
            rest += piece

        if path == "/declared":
            body = BODY.encode()
            connection.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n"
                + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        elif path == "/chunked":
            connection.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
            for piece in PIECES:
                payload = piece.encode()
                connection.sendall(f"{len(payload):X}\r\n".encode() + payload + b"\r\n")
            connection.sendall(b"0\r\n\r\n")
        elif path == "/until-close":
            # No length and no chunking: the body ends when the socket does.
            connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\n" + BODY.encode())
            connection.shutdown(socket.SHUT_WR)
        elif path == "/echo":
            connection.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n"
                + f"Content-Length: {len(rest)}\r\n\r\n".encode() + rest)
        elif path == "/stream":
            connection.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n")
            for frame in FRAMES:
                # The wait is deliberate: a client reading this must come back
                # empty-handed between frames rather than blocking on the read.
                time.sleep(0.25)
                payload = f"data: {frame}\n\n".encode()
                connection.sendall(f"{len(payload):X}\r\n".encode() + payload + b"\r\n")
            connection.sendall(b"0\r\n\r\n")
        else:
            body = b"no such thing"
            connection.sendall(
                b"HTTP/1.1 404 Not Found\r\nContent-Type: text/plain\r\n"
                + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--nilstd", required=True)
    arguments = parser.parse_args()

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    port = listener.getsockname()[1]

    stop = threading.Event()
    threading.Thread(target=serve, args=(listener, stop), daemon=True).start()

    try:
        with tempfile.TemporaryDirectory(prefix="nil-http-client-") as held:
            program = Path(held) / "http_client"
            built = subprocess.run(
                [arguments.compiler, "-I", arguments.nilstd, "-o", str(program), str(FIXTURE)],
                capture_output=True, text=True, timeout=900)
            if built.returncode != 0 or not program.exists():
                print(f"error: the fixture did not compile:\n{built.stdout}{built.stderr}", file=sys.stderr)
                return 1

            environment = dict(os.environ)
            environment["NIL_HTTP_TEST_PORT"] = str(port)
            done = subprocess.run([str(program)], capture_output=True, text=True,
                                  timeout=180, env=environment)
            if done.returncode != 0:
                print(f"error: the fixture exited {done.returncode}:\n{done.stdout}{done.stderr}",
                      file=sys.stderr)
                return 1

            reported = [line for line in done.stdout.splitlines() if line.strip()]
            if reported != EXPECTED:
                print("error: the client did not read every shape correctly", file=sys.stderr)
                print("--- expected ---\n" + "\n".join(EXPECTED), file=sys.stderr)
                print("--- observed ---\n" + "\n".join(reported), file=sys.stderr)
                return 1
    finally:
        stop.set()
        listener.close()

    print("http client: declared, chunked, closed-ended and streamed bodies read correctly; "
          "a status that is not 200 is an answer; a closed port is a failure")
    return 0


if __name__ == "__main__":
    sys.exit(main())
