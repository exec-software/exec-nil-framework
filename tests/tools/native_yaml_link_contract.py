"""Link and run YAML decoding with both build-tree and relocated NIL tools."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile


SOURCE = r'''module nil.tests.native_yaml_link

import nil.std.core
import nil.std.nildata

fn main() -> i32
    let decoded = from_yaml("enabled: true\nmodels: [one, two]\n")
    if decoded.is_error() then
        println(decoded.unwrap_error())
        return 1
    end if
    let encoded = to_json(decoded.unwrap())
    if encoded.is_error() then return 2 end if
    println(encoded.unwrap())
    return 0
end fn
'''


def run(cwd, *command):
    return subprocess.run(command, cwd=cwd, check=True, capture_output=True, text=True, timeout=40)


def verify_output(root, executable):
    result = run(root, executable)
    assert not result.stderr, result.stderr
    assert json.loads(result.stdout) == {"enabled": True, "models": ["one", "two"]}, result.stdout


def verify(compiler, assembler, linker, stdlib, source, library, label):
    root = source.parent
    arguments = (compiler, "-I", stdlib)
    analysis = json.loads(run(root, *arguments, "--analyze", source).stdout)
    assert str(library) in analysis["compilerFiles"], analysis

    native = root / f"{label} via compiler"
    run(root, *arguments, "--quiet", "--native", "-o", native, source)
    verify_output(root, native)

    bytecode = root / f"{label}.nil"
    compiled_object = root / f"{label}.o"
    host = root / f"{label} via linker"
    run(root, *arguments, "--quiet", "--no-bundle", "-o", bytecode, source)
    run(root, assembler, "-o", compiled_object, bytecode)
    run(root, linker, "-o", host, compiled_object)
    verify_output(root, host)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--assembler", type=Path, required=True)
    parser.add_argument("--linker", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--yaml-library", type=Path, required=True)
    parser.add_argument("--nilstd", type=Path, required=True)
    args = parser.parse_args()
    compiler, assembler, linker = [tool.resolve() for tool in (args.compiler, args.assembler, args.linker)]
    runtime = args.runtime.resolve()
    stdlib = args.nilstd.resolve()
    library = args.yaml_library.absolute()
    with tempfile.TemporaryDirectory(prefix="nil yaml's work ") as directory:
        root = Path(directory)
        source = root / "yaml fixture.ny"
        source.write_text(SOURCE, encoding="utf-8")
        verify(compiler, assembler, linker, stdlib, source, library, "build tree")

        sdk = root / "relocated sdk"
        native = sdk / "nillib/native"
        native.mkdir(parents=True)
        moved_compiler = sdk / compiler.name
        moved_linker = sdk / linker.name
        shutil.copy2(compiler, moved_compiler)
        shutil.copy2(linker, moved_linker)
        shutil.copy2(runtime, native / runtime.name)
        verify(moved_compiler, assembler, moved_linker, stdlib, source, library, "relocated")
    print("Both native linkers decoded YAML using the build-tree and relocated SDK.")


if __name__ == "__main__":
    main()
