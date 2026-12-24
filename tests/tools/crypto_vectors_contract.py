#!/usr/bin/env python3
"""Run the pure-Ny crypto suites against their published vectors.

ChaCha20, Poly1305 and ChaCha20-Poly1305 are implemented in Ny under
nilstd/src/security/, and each carries a suite under nilstd/tests/security/
that checks it against the vectors in RFC 8439. Those suites were written and
verified by hand, and nothing ran them: CMakeLists referenced nilstd/tests
nowhere, so a regression in any of the three would have been invisible until
somebody compiled a suite by hand again.

The AEAD had exactly such a bug when this harness was written. Its mac_data
carried the BIT count where RFC 8439 section 2.8.1 wants the BYTE count, so it
round-tripped perfectly -- encrypt and decrypt shared the same wrong
construction -- and disagreed with every other implementation on earth. A
round-trip test cannot catch that. Only a published vector can, which is why
this harness runs the vectors rather than the round trips.

Each suite prints `[pass]`/`[fail]` lines and exits non-zero on failure. Both
are checked: a suite that printed failure and exited zero would otherwise pass,
which is a real failure mode in this repository's history.
"""

import argparse
import pathlib
import subprocess
import sys
import tempfile

SUITES = [
    ("chacha20", "ChaCha20 stream cipher, RFC 8439 2.3.2 and 2.4.2"),
    ("poly1305", "Poly1305 one-time MAC, RFC 8439 2.5.2"),
    ("chacha20_poly1305", "ChaCha20-Poly1305 AEAD, RFC 8439 2.8.2"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--compiler", required=True)
    ap.add_argument("--interpreter", required=True)
    ap.add_argument("--nilstd", required=True)
    ap.add_argument("--tests", required=True)
    args = ap.parse_args()

    tests_root = pathlib.Path(args.tests)
    failures = []

    with tempfile.TemporaryDirectory() as workdir:
        for name, what in SUITES:
            source = tests_root / "security" / f"{name}_tests.ny"
            if not source.exists():
                failures.append(f"{name}: no suite at {source}")
                continue

            artifact = pathlib.Path(workdir) / f"{name}.nil"
            built = subprocess.run(
                [args.compiler, "--quiet", "--sdk-path", args.nilstd,
                 "-I", str(tests_root), "--no-bundle",
                 "-o", str(artifact), str(source)],
                capture_output=True, text=True)
            if built.returncode != 0:
                failures.append(f"{name}: compile failed\n    "
                                + (built.stdout + built.stderr).strip()
                                  .replace("\n", "\n    "))
                continue

            run = subprocess.run([args.interpreter, str(artifact)],
                                 capture_output=True, text=True)
            output = run.stdout + run.stderr

            # The exit code AND the output. A suite that prints failure and
            # exits zero is the bug this check exists to refuse.
            if run.returncode != 0:
                failures.append(f"{name}: exited {run.returncode}\n    "
                                + output.strip().replace("\n", "\n    "))
                continue
            if "[fail]" in output or "FAIL" in output:
                failures.append(f"{name}: reported a failure while exiting 0\n    "
                                + output.strip().replace("\n", "\n    "))
                continue
            if "[pass]" not in output:
                failures.append(f"{name}: produced no [pass] line; the suite may "
                                f"not have run its vectors\n    "
                                + output.strip().replace("\n", "\n    "))
                continue

            print(f"  {name:<20} {what}")
            for line in output.splitlines():
                if line.startswith("[pass]"):
                    print(f"    {line}")

    if failures:
        print(f"\ncrypto vector failure(s): {len(failures)}", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        return 1

    print(f"\n{len(SUITES)} crypto suite(s) checked against their published vectors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
