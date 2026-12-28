"""Exercise the interpreter's verified TLS transport against an owned peer."""

import argparse
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import tempfile
import time


def openssl(directory, executable, *arguments):
    subprocess.run(
        [executable, *arguments], cwd=directory, check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15,
    )


def make_certificates(directory, executable):
    for name in ("root", "unrelated"):
        openssl(directory, executable, "req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", f"{name}.key", "-out", f"{name}.pem", "-subj", f"/CN={name}",
                "-days", "2", "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    openssl(directory, executable, "req", "-new", "-newkey", "rsa:2048", "-nodes",
            "-keyout", "server.key", "-out", "server.csr", "-subj", "/CN=common-name.test")
    config = directory / "server.ext"
    config.write_text("basicConstraints=critical,CA:FALSE\nextendedKeyUsage=serverAuth\n"
                      "subjectAltName=DNS:service.test,IP:127.0.0.1,IP:::1\n", encoding="ascii")
    openssl(directory, executable, "x509", "-req", "-in", "server.csr", "-CA", "root.pem",
            "-CAkey", "root.key", "-CAcreateserial", "-days", "2", "-out", "server.pem",
            "-extfile", str(config))


def server_context(directory, names, identity):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(directory / f"{identity}.pem", directory / f"{identity}.key")
    context.sni_callback = lambda _connection, name, _context: names.append(name)
    return context


def raw_peer(listener, mode):
    connection, _ = listener.accept()
    with connection:
        connection.settimeout(4)
        if mode == "reset":
            assert connection.recv(512)[:1] == b"\x16"
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            return
        seen = bytearray()
        while fragment := connection.recv(4096):
            seen.extend(fragment)
            assert len(seen) <= 65536
        if mode == "cancel":
            assert seen[:1] == b"\x16" and b"must-not-be-sent" not in seen
        else:
            assert not seen, "invalid trust must never write to the peer"


def tls_peer(listener, context, mode):
    raw, _ = listener.accept()
    with raw:
        raw.settimeout(5)
        try:
            connection = context.wrap_socket(raw, server_side=True)
        except ssl.SSLError:
            assert mode == "reject"
            return
        with connection:
            if mode == "reject":
                assert not connection.recv(1), "unverified client sent application data"
                return
            expected = "é".encode() * 131072
            received = bytearray()
            time.sleep(0.04)
            while len(received) < len(expected):
                fragment = connection.recv(4096)
                assert fragment, "client closed TLS upload prematurely"
                received.extend(fragment)
            assert received == expected
            connection.sendall(b"t\xc3")
            time.sleep(0.025)
            connection.sendall(b"\xa9")
            if mode == "truncate":
                os.close(connection.detach())
            else:
                try:
                    connection.unwrap().close()
                except ssl.SSLError:
                    # net.close aborts the client's side after observing EOF.
                    pass


def certificate_pin(certificate):
    der = ssl.PEM_cert_to_DER_cert(certificate.read_text(encoding="ascii"))
    return "sha256/" + b64encode(sha256(der).digest()).decode("ascii")


def run_case(interpreter, artifact, directory, peer, trust, mode, expected, use_default_paths=False,
             authentication="ca", identity="server"):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(6)
        names = []
        port = listener.getsockname()[1]
        with ThreadPoolExecutor(max_workers=1) as executor:
            if mode in ("cancel", "invalid-trust", "reset"):
                peer_run = executor.submit(raw_peer, listener, mode)
            else:
                peer_run = executor.submit(tls_peer, listener, server_context(directory, names, identity), mode)
            env = os.environ.copy()
            env.pop("SSL_CERT_FILE", None)
            env.pop("SSL_CERT_DIR", None)
            if use_default_paths:
                env["SSL_CERT_FILE"] = str(directory / "root.pem")
            checked = subprocess.run(
                [interpreter, "--no-ai", str(artifact), "--", str(port), peer, trust, mode, authentication],
                capture_output=True, text=True, check=False, timeout=7, env=env,
            )
            assert checked.returncode == 0 and expected in checked.stdout, (
                mode, peer, checked.returncode, checked.stdout, checked.stderr
            )
            peer_run.result(timeout=6)
            if mode not in ("cancel", "invalid-trust", "reset"):
                expected_sni = None if peer.startswith("127.") else peer
                assert names == [expected_sni], (peer, names)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--interpreter", required=True)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--openssl", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nil-verified-tls-") as temporary:
        directory = Path(temporary)
        make_certificates(directory, args.openssl)
        trust = str(directory / "root.pem")
        wrong_trust = str(directory / "unrelated.pem")
        fifo = directory / "blocked-trust.pem"
        os.mkfifo(fifo)
        for binary in (False, True):
            artifact = directory / ("tls-binary.nil" if binary else "tls-text.nil")
            subprocess.run(
                [args.compiler, "--quiet", "--no-bundle", *(["--emit-binary-nil"] if binary else []),
                 "-I", str(args.root / "nilstd" / "src"), "-o", str(artifact),
                 str(args.root / "tests" / "matrix" / "io" / "net-verified-tls.matrix")],
                check=True, timeout=60,
            )
            def check(peer, trust_file, mode, wanted, default=False, **options):
                run_case(args.interpreter, artifact, directory, peer, trust_file, mode, wanted, default, **options)

            check("service.test", trust, "exchange", "verified TLS exchange")
            check("service.test", "", "exchange", "verified TLS exchange", True)
            check("127.0.0.1", trust, "exchange", "verified TLS exchange")
            check("wrong.test", trust, "reject", "hostname mismatch")
            check("127.0.0.2", trust, "reject", "IP address mismatch")
            check("service.test", wrong_trust, "reject", "certificate verification failed")
            check("service.test", "", "reject", "certificate verification failed")
            check("service.test", str(directory / "missing.pem"), "invalid-trust", "could not load")
            check("service.test", str(fifo), "invalid-trust", "could not load")
            check("service.test", trust, "cancel", "pending TLS cancelled")
            check("service.test", trust, "reset", "TLS handshake failed")
            check("service.test", trust, "truncate", "truncation rejected")
            pinned = certificate_pin(directory / "unrelated.pem")
            wrong = certificate_pin(directory / "root.pem")
            check("paired-host.test", pinned, "exchange", "verified TLS exchange", authentication="pin", identity="unrelated")
            check("127.0.0.1", pinned, "exchange", "verified TLS exchange", authentication="pin", identity="unrelated")
            check("paired-host.test", wrong, "reject", "does not match the expected pin", authentication="pin", identity="unrelated")
            check("paired-host.test", "", "invalid-trust", "invalid SHA-256 TLS leaf pin", authentication="pin")
            check("paired-host.test", pinned[:-2] + "B=", "invalid-trust", "invalid SHA-256 TLS leaf pin", authentication="pin")
    print("Verified CA and exact leaf-pin TLS, DNS and IP peers, rejected payloads, cancellation, and truncation on textual and binary NIL.")


if __name__ == "__main__":
    main()
