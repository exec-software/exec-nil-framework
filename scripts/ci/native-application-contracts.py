#!/usr/bin/env python3
"""Require actual LLVM applications, release labels and hosted I/O on this host."""

import argparse
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET


EXPECTED = {"ny.cast-contract", "nil.unicode-scalar-contract", "nil.library-assertion-paths",
            "nilbuild.release-source-paths", "nil.hosted-io-abi",
            "ny.routes.counted-native-text", "ny.routes.counted-native-text-matrix"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    report = args.report.resolve()
    pattern = "^(" + "|".join(map(re.escape, sorted(EXPECTED))) + ")$"
    subprocess.run(["ctest", "--test-dir", args.build, "-C", "Release",
                    "--no-tests=error", "--output-on-failure",
                    "--output-junit", report, "-R", pattern], check=True)
    cases = list(ET.parse(report).iter("testcase"))
    if len(cases) != len(EXPECTED) or {case.get("name") for case in cases} != EXPECTED:
        raise SystemExit("Incomplete native application test selection")
    for case in cases:
        name = case.get("name")
        if case.get("status") != "run" or any(case.find(tag) is not None
                                              for tag in ("skipped", "failure", "error")):
            raise SystemExit(f"{name} did not pass")
        if name == "ny.cast-contract" and "native boundaries tested" not in case.findtext("system-out", ""):
            raise SystemExit("Native cast routes did not run")
        if (name == "nil.unicode-scalar-contract" and
                "Unicode scalar ABI and freestanding rejections passed" not in case.findtext("system-out", "")):
            raise SystemExit("Native Unicode scalar routes did not run")


if __name__ == "__main__":
    main()
