"""Verify the local NIC inventory with a process-private getifaddrs fixture."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


EXPECTED = (
    "ether0|IPv4|198.51.100.8|up|external|0\n"
    "ether0|IPv6|fe80::af|up|external|9\n"
    "ether1|IPv4|192.0.2.10|down|external|0\n"
    "ether1|IPv6|fe80::af|down|external|22\n"
    "vpn0|IPv6|2001:db8::42|up|external|0\n"
    "lo|IPv4|127.0.0.1|up|loopback|0\n"
    "lo|IPv6|::1|up|loopback|0\n"
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    args = parser.parse_args()
    if not args.fixture.is_file():
        parser.error("Build the nil_net_interfaces_fixture target before running this check.")
    source = args.root / "tests/matrix/io/net-interfaces.matrix"
    stdlib = args.root / "nilstd/src"
    modes = [
        ("fixture", 0, EXPECTED),
        ("empty", 0, ""),
        ("failure", 1, "net.local_interface_addresses: could not read assigned network addresses\n"),
    ]
    with tempfile.TemporaryDirectory(prefix="nil-network-interfaces-") as temporary:
        artifact = Path(temporary) / "interfaces.nil"
        for binary in (False, True):
            flags = ["--emit-binary-nil"] if binary else []
            subprocess.run([str(args.compiler), "--quiet", "--no-bundle", *flags, "-I", str(stdlib),
                            "--output", str(artifact), str(source)], check=True, timeout=15)
            for mode, status, output in modes:
                env = os.environ | {"LD_PRELOAD": str(args.fixture), "NIL_TEST_INTERFACE_MODE": mode}
                result = subprocess.run([str(args.interpreter), "--no-ai", str(artifact)], env=env,
                                        text=True, capture_output=True, timeout=5)
                assert (result.returncode, result.stdout, result.stderr) == (status, output, ""), (
                    f"Interface fixture failed in {mode} mode with status {result.returncode}"
                )
    print("Local interface names, numeric addresses, flags, scope, empty results and errors verified on both NIL encodings.")


if __name__ == "__main__":
    main()
