#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Exercise the configure-time diagnostic without a network or a compiler."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cmake", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nil source checkout ") as directory:
        root = Path(directory)
        (root / "cmake").mkdir()
        shutil.copy2(ROOT / "cmake/NilSourceUnits.cmake", root / "cmake")
        shutil.copy2(ROOT / "CMakeLists.txt", root)
        # A plain clone contains empty mount points. Exercise the actual entry
        # before project() can trigger compiler detection or package lookup.
        for path in json.loads((ROOT / "nilf.units.json").read_text()):
            (root / path).mkdir(parents=True)

        def check(arguments, *missing):
            result = subprocess.run([args.cmake, *arguments], cwd=root, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
            if not missing:
                assert result.returncode == 0, result.stdout
                return
            output = " ".join(result.stdout.split())
            assert result.returncode != 0, output
            assert "git submodule update --init --recursive" in output, output
            assert all(name in output for name in missing), output
            assert "compiler identification" not in output, output

        check(["-S", ".", "-B", "empty"], "nilcompiler/CMakeLists.txt", "nilstd/src")
        # A partial fetch can have the compiler and still lack the runtime.
        for path in ("nilcompiler", "nilinterpreter", "nillsp", "nildebugger",
                     "nilassembler", "nillinker", "nilbuild", "niltest", "aperture", "nilprofile"):
            (root / path / "CMakeLists.txt").touch()
        (root / "nilstd/src").mkdir()
        check(["-S", ".", "-B", "partial"], "nilruntime-freestanding/freestanding_runtime.cpp")
        (root / "nilruntime-freestanding/freestanding_runtime.cpp").touch()
        (root / "check.cmake").write_text(
            'include(cmake/NilSourceUnits.cmake)\nnil_check_source_units("${CMAKE_CURRENT_LIST_DIR}")\n')
        check(["-DNIL_BUILD_EXPERIMENTAL_TOOLS=OFF", "-P", "check.cmake"])
        check(["-DNIL_BUILD_EXPERIMENTAL_TOOLS=ON", "-P", "check.cmake"],
              "nilschema/CMakeLists.txt", "nilagent/CMakeLists.txt")
        for path in ("nilschema", "nilagent"):
            (root / path / "CMakeLists.txt").touch()
        check(["-DNIL_BUILD_EXPERIMENTAL_TOOLS=ON", "-P", "check.cmake"])
    print("Plain clone, partial checkout and optional component checks passed.")


if __name__ == "__main__":
    main()
