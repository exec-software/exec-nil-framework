"""Validate generated TLS identities locally without opening sockets."""
import argparse
import base64
import hashlib
from pathlib import Path
import ssl
import subprocess
import tempfile


def run(arguments):
    result = subprocess.run(arguments, capture_output=True, timeout=15)
    assert b"PRIVATE KEY" not in result.stdout + result.stderr
    assert result.returncode == 0, (arguments[0], result.returncode, result.stderr)
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--interpreter", required=True)
    parser.add_argument("--openssl", required=True)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nil-tls-identity-") as temporary:
        root = Path(temporary)
        for mode in ([], ["--emit-binary-nil"]):
            artifact = root / "contract.nil"
            run([args.compiler, "--quiet", "--no-bundle", *mode, "-I", args.root / "nilstd/src",
                 "-o", artifact, args.root / "tests/matrix/net/tls_identity.matrix"])
            output = run([args.interpreter, "--no-ai", artifact]).decode()
            pin, certificate = output.strip().split("\n", 1)
            der = ssl.PEM_cert_to_DER_cert(certificate)
            assert pin == "sha256/" + base64.b64encode(hashlib.sha256(der).digest()).decode()
            cert_file = root / "fixture.pem"
            cert_file.write_text(certificate + "\n")
            shown = run([args.openssl, "x509", "-in", cert_file, "-noout", "-text"]).decode()
            for expected in ("Issuer: CN = NIL Test Server", "Subject: CN = NIL Test Server",
                             "prime256v1", "ecdsa-with-SHA256", "CA:FALSE",
                             "Digital Signature, Key Agreement", "TLS Web Server Authentication"):
                assert expected in shown, expected
            run([args.openssl, "verify", "-check_ss_sig", "-CAfile", cert_file, cert_file])
    print("TLS certificate creation, PEM/key validation, and independent DER pin checks passed.")


if __name__ == "__main__":
    main()
