#!/usr/bin/env python3
"""Run the pure-Ny reference examples with the standalone and optionally embedded VM.

A previous AEAD length-unit error survived a round trip because both directions
agreed with one another. Check the complete reference bytes, the exit status
and explicit results from each suite. Never accept a round trip on its own.
"""

import argparse
import pathlib
import subprocess
import sys
import tempfile

# Require the individual reference checks. A round trip alone does not
# establish that the published examples ran.
SUITES = {
    "chacha20": ("ChaCha20 RFC 8439 2.4.2 encryption vector",),
    "poly1305": ("Poly1305 RFC 8439 2.5.2 vector",),
    "chacha20_poly1305": ("AEAD RFC 8439 2.8.2 complete vector",
                          "AEAD four-byte AAD regression",
                          "AEAD rejects a tampered ciphertext"),
    "kdf": ("HMAC-SHA256 RFC 4231 case 1", "HMAC-SHA256 RFC 4231 case 2",
            "HMAC-SHA256 RFC 4231 case 6 (long key)", "PBKDF2-HMAC-SHA256 RFC 7914 section 11",
            "HKDF-SHA256 RFC 5869 case 1"),
}


def verify(args, workdir, name, checks, embedded):
    source = pathlib.Path(args.tests) / "security" / f"{name}_tests.ny"
    if not source.is_file():
        raise ValueError(f"no suite at {source}")
    artifact = workdir / (name if embedded else f"{name}.nil")
    options = [] if embedded else ["--no-bundle"]
    built = subprocess.run(
        [args.compiler, "--quiet", "--sdk-path", args.nilstd, "-I", args.tests,
         *options, "-o", str(artifact), str(source)], capture_output=True, text=True)
    if built.returncode:
        raise ValueError(f"compile failed\n{built.stdout}{built.stderr}")
    command = [str(artifact)] if embedded else [args.interpreter, str(artifact)]
    run = subprocess.run(command, capture_output=True, text=True)
    output = run.stdout + run.stderr
    if run.returncode or "fail" in output.casefold():
        raise ValueError(f"exit {run.returncode}\n{output}")
    passed = set(run.stdout.splitlines())
    missing = [check for check in checks if "[pass] " + check not in passed]
    if missing:
        raise ValueError(f"missing checks: {', '.join(missing)}")
    for line in run.stdout.splitlines():
        if line.startswith("[pass]"):
            print(f"    {line}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--compiler", required=True)
    ap.add_argument("--interpreter", required=True)
    ap.add_argument("--nilstd", required=True)
    ap.add_argument("--tests", required=True)
    ap.add_argument("--also-bundle", action="store_true",
                    help="repeat each suite in a host-executable embedded VM")
    args = ap.parse_args()
    failures = []
    routes = (False, True) if args.also_bundle else (False,)
    with tempfile.TemporaryDirectory() as workdir:
        for embedded in routes:
            for name, checks in SUITES.items():
                label = f"{name} ({'bundle' if embedded else 'interpreter'})"
                print(f"  {label}", flush=True)
                try:
                    verify(args, pathlib.Path(workdir), name, checks, embedded)
                except (OSError, ValueError) as error:
                    failures.append(f"{label}: {error}")

    if failures:
        for failure in failures:
            print(failure, file=sys.stderr)
        return 1

    print(f"{len(SUITES)} crypto suites passed on {len(routes)} runtime route(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
