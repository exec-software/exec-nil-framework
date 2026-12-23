#!/usr/bin/env python3
"""Check that nilassembler --target emits objects for the requested platform.

Only containers and machine types are checked here. Executing a cross-built
object needs a device, emulator or simulator and is qualified separately.
"""
import argparse
import pathlib
import struct
import subprocess
import tempfile

ELF_X86_64, ELF_AARCH64 = 62, 183
MACHO_64, MACHO_ARM64, MACHO_X86_64 = 0xFEEDFACF, 0x0100000C, 0x01000007
TARGETS = {
    "aarch64-linux-gnu": ("elf", ELF_AARCH64),
    "x86_64-linux-gnu": ("elf", ELF_X86_64),
    "arm64-apple-macos13": ("macho", MACHO_ARM64),
    "x86_64-apple-macos13": ("macho", MACHO_X86_64),
}
SOURCES = {
    "sample.ny": 'fn main() -> i32\n    println("cross")\n    return 0\nend fn\n',
    "sample.matrix": "book sample\n\nmain returns override integer begin paragraph\n"
                     '    say "cross"\n    give 0\nend paragraph\n',
}


def machine(data: bytes):
    if data[:4] == b"\x7fELF":
        return "elf", struct.unpack_from("<H", data, 18)[0]
    magic, cpu = struct.unpack_from("<II", data)
    return ("macho", cpu) if magic == MACHO_64 else ("unknown", magic)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--assembler", required=True)
    args = parser.parse_args()

    def run(*command):
        return subprocess.run([str(part) for part in command], capture_output=True,
                              text=True, timeout=60)

    with tempfile.TemporaryDirectory(prefix="nil-cross-target-") as directory:
        work = pathlib.Path(directory)
        for name, source in SOURCES.items():
            (work / name).write_text(source, encoding="utf-8")
            nil = work / (name + ".nil")
            built = run(args.compiler, "--no-bundle", "--no-stdlib", work / name, "-o", nil)
            assert built.returncode == 0, built.stderr
            for triple, expected in TARGETS.items():
                output = work / f"{name}.{triple}.o"
                result = run(args.assembler, "--target", triple, "-o", output, nil)
                if "No available targets" in result.stderr:
                    print(f"SKIP: this LLVM has no backend for {triple}")
                    return 77
                assert result.returncode == 0, (triple, result.stderr)
                assert machine(output.read_bytes()) == expected, triple

        refused = work / "refused.o"
        for arguments in (["--target", "bogus-none-none"], ["--target", ""],
                          ["--target", "aarch64-linux-gnu"] * 2):
            result = run(args.assembler, *arguments, "-o", refused, nil)
            assert result.returncode != 0 and not refused.exists(), arguments
    print(f"cross targets: {len(SOURCES) * len(TARGETS)} objects and 3 refusals checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
