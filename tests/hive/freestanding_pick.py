#!/usr/bin/env python3
"""Link the Matrix span query at a high x86-64 address with no library or startup files."""

import argparse
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "tools"))
from native_symbol_surface import object_profile, undefined_symbols


# Only the test runner uses a Linux exit. The Matrix object imports nothing.
ENTRY = """
.text
.globl _start
_start:
    call probe
    movl %eax, %edi
    movl $60, %eax
    syscall
    ud2
.section .note.GNU-stack,"",@progbits
"""

PROBE = r"""
#include "hivespan.h"

#define CHECK(test) do { if (!(test)) return __LINE__; } while (0)

extern "C" int probe() {
    static const int32_t spans[] = {
        377, 181, 4, INT32_MIN,
        378, 181, 1, INT32_MIN,
        511, 287, 1, INT32_MAX,
    };
    CHECK(hivespan__owner(nullptr, 0, 1, 1, 0, 0) == -1);
    CHECK(hivespan__owner(spans, 3, 512, 288, 377, 181) == 0);
    CHECK(hivespan__owner(spans, 3, 512, 288, 378, 181) == 1);
    CHECK(hivespan__owner(spans, 3, 512, 288, 379, 181) == 0);
    CHECK(hivespan__owner(spans, 3, 512, 288, 381, 181) == -1);
    CHECK(hivespan__owner(spans, 3, 512, 288, 378, 180) == -1);
    CHECK(hivespan__owner(spans, 3, 512, 288, 511, 287) == 2);
    CHECK(hivespan__owner(spans, -1, 512, 288, 378, 181) == -2);

    // Empty input still requires valid coordinates and dimensions.
    for (int side = 0; side < 2; ++side) {
        CHECK(hivespan__owner(nullptr, 0, side, 1 - side, 0, 0) == -2);
        CHECK(hivespan__owner(nullptr, 0, 16384 + side, 16385 - side, 0, 0) == -2);
        CHECK(hivespan__owner(nullptr, 0, 1, 1, -side, side - 1) == -2);
        CHECK(hivespan__owner(nullptr, 0, 1, 1, side, 1 - side) == -2);
    }
    CHECK(hivespan__owner(nullptr, 0, INT64_C(4294967297), 1, 0, 0) == -2);
    CHECK(hivespan__owner(nullptr, 0, 1, 1, 0, INT64_C(4294967296)) == -2);

    // A hit must never mask a bad record elsewhere in the list.
    int32_t mixed[] = {0, 0, 2, 0, 0, 0, 1, 1, 1, 1, 1, 2};
    CHECK(hivespan__owner(mixed, 3, 2, 2, 0, 0) == 1);
    mixed[2] = 0;
    CHECK(hivespan__owner(mixed, 3, 2, 2, 0, 0) == -2);
    mixed[2] = 2;
    for (int field = 8; field <= 10; ++field) {
        mixed[field] = -1;
        CHECK(hivespan__owner(mixed, 3, 2, 2, 0, 0) == -2);
        mixed[field] = 2;
        CHECK(hivespan__owner(mixed, 3, 2, 2, 0, 0) == -2);
        mixed[field] = 1;
    }
    mixed[10] = INT32_MAX;
    CHECK(hivespan__owner(mixed, 3, 2, 2, 0, 0) == -2);

    static int32_t full[4 * 2049];
    for (int i = 0; i < 2049; ++i) {
        full[4*i + 1] = 16383;
        full[4*i + 2] = 16384;
    }
    CHECK(hivespan__owner(full, 2048, 16384, 16384, 16383, 16383) == 2047);
    CHECK(hivespan__owner(full, 2049, 16384, 16384, 16383, 16383) == -2);
    return 0;
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--object", type=Path, required=True)
    parser.add_argument("--cc", required=True, help="C++ compiler for the consumer")
    args = parser.parse_args()
    if object_profile(args.object) != ("ELF", "x86_64"):
        raise AssertionError("expected an x86-64 ELF relocatable object")
    if undefined_symbols(args.object) != (set(), {"hivespan__owner"}):
        raise AssertionError("expected only hivespan__owner and no imports")
    if sys.platform != "linux" or platform.machine().lower() not in ("x86_64", "amd64"):
        print("Object verified. Execution requires Linux x86-64.")
        return

    with TemporaryDirectory(prefix="hivespan-") as folder:
        entry, probe, exe = (Path(folder) / name for name in ("entry.S", "probe.cpp", "runner"))
        entry.write_text(ENTRY)
        probe.write_text(PROBE)
        subprocess.run([args.cc, "-std=c++11", "-ffreestanding", "-fno-stack-protector",
                        "-mno-red-zone", "-mcmodel=large", "-static", "-nostdlib",
                        "-Wl,--build-id=none,-Ttext=0x600000001000",
                        "-I", ROOT / "hive" / "native", entry, probe, args.object, "-o", exe],
                       check=True, timeout=30)
        result = subprocess.run([exe], timeout=10)
        if result.returncode:
            raise AssertionError(f"freestanding owner check failed at probe line {result.returncode}")
    print("PASS: hivespan__owner C ABI, full list validation, no imports and high-address link")


if __name__ == "__main__":
    main()
