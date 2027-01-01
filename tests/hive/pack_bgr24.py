#!/usr/bin/env python3
"""Check packed pixel calls through Hivemind and their direct NIL contract."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import Graph, link


OP = "INTEROP_CALL intrinsic image.try_pack_bgr24 6 bool"


def program():
    g = Graph()
    pixels = g.array(0x123456, -5517841, kind="i32")
    output = g.call("nil::std::collections::new_u8", 26, g(90).cast("u8"))
    pack = "nil::std::image::try_pack_bgr24"
    g.print(g.call(pack, pixels, 2, 1, 2, output, 1))
    # This call would overwrite the first packed row if checks ran too late.
    g.print(g.call(pack, pixels, 2, 1, 2, output, 3))
    for i in range(26):
        g.print(output[i].cast("i32"))
    g.ret(0)
    return link("nil.std.collections") + link("nil.std.image.raster") + bytes(g)


def direct(operation):
    return f"""module pixel_contract
function main() -> i32:
PUSH_CONST 3
PUSH_CONST 0
CAST u8
INTEROP_CALL intrinsic array.new_u8 2 array<u8> u8
STORE_LOCAL target
PUSH_CONST 1193046
NEW_ARRAY_LITERAL 1 i32
PUSH_CONST 1
PUSH_CONST 1
PUSH_CONST 1
LOAD_LOCAL target
PUSH_CONST 0
{operation}
CALL println 1
LOAD_LOCAL target
PUSH_CONST 0
INTEROP_CALL intrinsic array.get 2 u8 u8
CAST i32
CALL println 1
PUSH_CONST 0
RET
end function
"""


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    assembler = args.assembler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)

    with tempfile.TemporaryDirectory(prefix="hive-bgr24-") as directory:
        root = Path(directory)
        source, artifact = root / "pack.hvb", root / "pack.nil"
        source.write_bytes(program())
        build = (compiler, "-q", "--no-stdlib", "-I", ROOT / "nilstd/src", source)
        row = [0x56, 0x34, 0x12] * 2 + [0xef, 0xcd, 0xab] * 2
        expected = "".join(f"{item}\n" for item in [1, 0, 90, *row, *row, 90])

        def run(*command, output=None, reject=None):
            result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=60)
            if reject is not None:
                if result.returncode <= 0 or reject not in result.stderr:
                    raise AssertionError(result)
            elif result.returncode or result.stderr or (output is not None and result.stdout != output):
                raise AssertionError(result)

        for flags in ((), ("--emit-binary-nil",)):
            run(*build, "--no-bundle", *flags, "-o", artifact)
            if not flags:
                instructions = [line.partition(";")[0].split()
                                for line in artifact.read_text(encoding="utf-8").splitlines()]
                if OP.split() not in instructions:
                    raise AssertionError(f"Missing typed packing operation {OP}")
            run(interpreter, "--strict-bounds", artifact, output=expected)
        if args.llvm == "ON":
            app = root / ("pack.exe" if os.name == "nt" else "pack")
            run(*build, "--native", "-o", app)
            run(app, output=expected)

        artifact.write_text(direct(OP), encoding="utf-8")
        run(interpreter, "--strict-bounds", artifact, output="1\n86\n")
        if args.llvm == "ON":
            run(assembler, "-o", root / "pack.o", artifact)
            # Also exercise the public wrapper path independently of the
            # compiler's ability to emit this fixed signature at a call site.
            wrapper = (
                '@intrinsic("image.try_pack_bgr24")\n'
                'function pack(pixels: array<i32>, width: i32, height: i32, scale: i32, '
                'target: array<u8>, offset: i32) -> bool:\nend function\n'
            )
            annotated = direct("CALL pack 6").replace("function main", wrapper + "function main")
            artifact.write_text(annotated, encoding="utf-8")
            run(assembler, "-o", root / "wrapper.o", artifact)
            artifact.write_text(annotated.replace("scale: i32", "scale: i64"), encoding="utf-8")
            run(assembler, "-o", root / "wrapper.o", artifact,
                reject="image.try_pack_bgr24 requires its exact typed signature")
        metadata = "image.try_pack_bgr24 requires 6 arguments and a bool result"
        for invalid, message in (
            (direct(OP.replace("6 bool", "5 bool")), metadata),
            (direct(OP.replace("6 bool", "6 i64")), metadata),
            (direct(OP).replace("PUSH_CONST 1193046\nNEW_ARRAY_LITERAL 1 i32", "LOAD_LOCAL target"),
             "image.try_pack_bgr24 requires array<i32>"),
        ):
            artifact.write_text(invalid, encoding="utf-8")
            run(interpreter, artifact, reject=message)
            if args.llvm == "ON":
                run(assembler, "-o", root / "pack.o", artifact, reject=message)


if __name__ == "__main__":
    main()
