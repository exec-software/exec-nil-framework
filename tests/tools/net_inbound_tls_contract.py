"""Check inbound TLS against private, locally generated loopback certificates."""

import argparse
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import time

from net_socket_contract import free_port, ipv6_loopback_port
from net_tls_contract import make_certificates, openssl


def make_chain(directory, executable):
    make_certificates(directory, executable)
    openssl(directory, executable, "req", "-new", "-newkey", "rsa:2048", "-nodes",
            "-keyout", "intermediate.key", "-out", "intermediate.csr", "-subj", "/CN=Fixture intermediate")
    config = directory / "intermediate.ext"
    config.write_text("basicConstraints=critical,CA:TRUE,pathlen:0\nkeyUsage=critical,keyCertSign,cRLSign\n", encoding="ascii")
    openssl(directory, executable, "x509", "-req", "-in", "intermediate.csr", "-CA", "root.pem",
            "-CAkey", "root.key", "-CAcreateserial", "-days", "2", "-out", "intermediate.pem", "-extfile", str(config))
    openssl(directory, executable, "x509", "-req", "-in", "server.csr", "-CA", "intermediate.pem",
            "-CAkey", "intermediate.key", "-CAcreateserial", "-days", "2", "-out", "server.pem", "-extfile", "server.ext")
    (directory / "chain.pem").write_bytes((directory / "server.pem").read_bytes() + (directory / "intermediate.pem").read_bytes())
    (directory / "server.key").chmod(0o600)


def connect(host, port, process):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline and process.poll() is None:
        try:
            return socket.create_connection((host, port), timeout=3)
        except ConnectionRefusedError:
            time.sleep(0.035)
    raise AssertionError(f"TLS server did not start, process status {process.poll()}")


def client_context(trust, version):
    context = ssl.create_default_context(cafile=str(trust))
    context.minimum_version = version
    context.maximum_version = version
    return context


def reject_client(host, port, trust, name, expected):
    context = client_context(trust, ssl.TLSVersion.TLSv1_3)
    with socket.create_connection((host, port), timeout=3) as raw:
        try:
            with context.wrap_socket(raw, server_hostname=name):
                raise AssertionError("an unverified server identity was accepted")
        except ssl.SSLCertVerificationError as error:
            assert expected in error.verify_message.lower(), error


def exchange(host, port, trust, version):
    context = client_context(trust, version)
    with socket.create_connection((host, port), timeout=3) as raw:
        with context.wrap_socket(raw, server_hostname=host, suppress_ragged_eofs=False) as client:
            assert client.version() == version.name.replace("TLSv1_", "TLSv1.")
            client.sendall(b"streamed over TLS")
            reply = bytearray()
            while fragment := client.recv(64):
                reply.extend(fragment)
            assert reply == b"reply from NIL"
            client.unwrap().close()


def verify(executable, artifact, directory, host, port):
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    base = [str(executable), "--no-ai", str(artifact), "--"]
    for address, chain, key, expected in (
        (host, "chain.pem", "root.key", "private key"),
        (host, "server.ext", "server.key", "certificate chain"),
        ("0.0.0.0", "chain.pem", "server.key", "non-wildcard"),
        ("::", "chain.pem", "server.key", "non-wildcard"),
        ("::ffff:0.0.0.0", "chain.pem", "server.key", "non-wildcard"),
        ("::ffff:127.0.0.1", "chain.pem", "server.key", "IPv4 mapping"),
        ("localhost", "chain.pem", "server.key", "numeric"),
    ):
        checked = subprocess.run(base + [address, str(port), chain, key],
                                 cwd=directory, capture_output=True, text=True, timeout=4)
        assert checked.returncode == 1 and expected in checked.stdout and not checked.stderr, checked
        with socket.socket(family) as still_free:
            still_free.bind((host, port))

    args = base + [host, str(port), "chain.pem", "server.key"]
    with subprocess.Popen(args, cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as server:
        try:
            with connect(host, port, server):
                reject_client(host, port, directory / "unrelated.pem", host, "issuer")
                wrong_name = "::2" if family == socket.AF_INET6 else "wrong.test"
                mismatch = "ip address mismatch" if family == socket.AF_INET6 else "hostname mismatch"
                reject_client(host, port, directory / "root.pem", wrong_name, mismatch)
                exchange(host, port, directory / "root.pem", ssl.TLSVersion.TLSv1_2)
                exchange(host, port, directory / "root.pem", ssl.TLSVersion.TLSv1_3)
                output, error = server.communicate(timeout=3)
                assert (server.returncode, output.strip(), error) == (0, "two encrypted exchanges closed cleanly", "")
        finally:
            if server.poll() is None:
                server.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--openssl", required=True)
    args = parser.parse_args()
    source = args.root / "tests/matrix/io/net-inbound-tls.matrix"
    stdlib = args.root / "nilstd/src"
    with tempfile.TemporaryDirectory(prefix="nil-inbound-tls-") as temporary:
        directory = Path(temporary)
        make_chain(directory, args.openssl)
        for binary in (False, True):
            artifact = directory / ("server-binary.nil" if binary else "server-text.nil")
            flags = ["--emit-binary-nil"] if binary else []
            subprocess.run([str(args.compiler), "--quiet", "--no-bundle", *flags, "-I", str(stdlib),
                            "--output", str(artifact), str(source)], check=True, timeout=15)
            verify(args.interpreter, artifact, directory, "127.0.0.1", free_port())
            if (ipv6_port := ipv6_loopback_port()) is not None:
                verify(args.interpreter, artifact, directory, "::1", ipv6_port)
    print("Inbound TLS 1.2/1.3, chain and hostname checks, pending-handshake isolation, and graceful close passed on both NIL encodings.")


if __name__ == "__main__":
    main()
