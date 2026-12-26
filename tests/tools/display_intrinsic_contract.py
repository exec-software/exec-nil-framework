#!/usr/bin/env python3
"""Reject invalid declarations and compare the display provider bridge across hosted routes."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("compiler", "interpreter", "provider", "incompatible", "layers", "partial"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--llvm", required=True, choices=("ON", "OFF"))
    args = parser.parse_args()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NIL_", "NY_"))}
    compiler = [args.compiler.resolve(), "--quiet", "--sdk-path", ROOT / "nilstd/src"]
    interpreter = [args.interpreter.resolve(), "--no-ai"]

    with tempfile.TemporaryDirectory(prefix="nil-display-") as temporary:
        work = Path(temporary)

        def run(*command, status=0):
            result = subprocess.run(command, cwd=work, env=env, capture_output=True,
                                    text=True, timeout=45, stdin=subprocess.DEVNULL)
            assert result.returncode == status, (command, result.stdout, result.stderr)
            return result

        source = work / "checked.ny"
        output = work / "program.nil"
        for op, signature, message in [
            ("unknown", "() -> bool", "Unknown display intrinsic"),
            ("open_session", "(path:i64) -> Result<i64,text>", "exact display ABI"),
            ("wait", "(session:i64,timeout:i32) -> Result<i64,text>", "exact display ABI"),
            ("save_layer", "(frame:i32) -> Result<i64,text>", "exact display ABI"),
            ("begin_layer", "(output:i64,layer:i32) -> Result<i64,text>", "exact display ABI"),
            ("begin_layer", "(output:i64) -> Result<i64,text>", "exact display ABI"),
            ("poll", "(session:i64) -> Result<bool,text>", "exact display ABI"),
            ("poll", "(ref session:i64) -> Result<i64,text>", "exact display ABI"),
        ]:
            source.write_text(f'''import nil.std.core.result
@intrinsic("display.v1.{op}")
fn dp_test{signature}
fn main() -> i32
 return 0
end fn
''')
            result = run(*compiler, "--no-bundle", "-o", output, source, status=1)
            assert message in result.stderr, result.stderr

        # Reject malformed signatures even when the front-end check is bypassed.
        source.write_text('''@intrinsic("display.v1.poll")
fn dp_test(session:i64) -> i64
fn main() -> i32
 let outcome = dp_test(1)
 return 0
end fn
''')
        run(*compiler, "--no-typecheck", "--no-bundle", "-o", output, source)
        assert "exact display ABI" in run(*interpreter, output, status=1).stderr
        if args.llvm == "ON":
            assert "exact display ABI" in run(*compiler, "--no-typecheck", "--native",
                                              "-o", output, source, status=1).stderr

        routes = ["text", "binary", "bundle"]
        if args.llvm == "ON":
            routes.extend(["native", "jit"])

        def check_route(source, route, expected):
            output = work / route
            flags = {"text": ["--no-bundle"], "binary": ["--no-bundle", "--emit-binary-nil"],
                     "bundle": [], "native": ["--native"], "jit": ["--native", "--jit"]}[route]
            result = run(*compiler, *flags, "-o", output, source)
            if route != "jit":
                result = run(*interpreter, output) if route in ("text", "binary") else run(output)
            assert result.stdout == expected and not result.stderr, (route, result)

        program = (ROOT / "tests/display_intrinsics.ny").read_text()
        for provider in (args.provider, args.partial, args.layers):
            source.write_text(program.replace('"GOOD_PROVIDER"', json.dumps(str(provider.resolve())))
                              .replace('"BAD_PROVIDER"', json.dumps(str(args.incompatible.resolve())))
                              .replace("HAS_LAYERS", "true" if provider == args.layers else "false"))
            for route in routes:
                check_route(source, route, "checked display provider\n")

        matrix = work / "layers.matrix"
        matrix.write_text((ROOT / "tests/display_layers.matrix").read_text()
                          .replace('"LAYER_PROVIDER"', json.dumps(str(args.layers.resolve()))))
        for route in routes:
            check_route(matrix, route, "checked Matrix layers\n")
        print("display ABI checked on " + ", ".join(routes))


if __name__ == "__main__":
    main()
