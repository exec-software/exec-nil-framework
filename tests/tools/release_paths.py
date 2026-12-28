#!/usr/bin/env python3
"""Keep implicit checkout paths out of release output while preserving explicit debug metadata."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


LITERAL = '/opt/nil-data/literal.ny'
# A reference forces the compiler to synthesize binding-cell instructions.
# to_upper exercises a reachable SDK implementation as well as the application.
SOURCES = {
    'ny': f"""import nil.std.text

fn bump(ref calls: i32) -> void
    calls = calls + 1
end fn

fn main() -> i32
    let mut calls: i32 = 0
    bump(ref calls)
    if to_upper("nIl") != "NIL" then return 2 end if
    assert.equal(calls, 1)
    println("{LITERAL}")
    return calls - 1
end fn
""",
    'matrix': f"""book release-check
read everything from nil.std.text

bump receives reference calls as override integer returns nothing begin paragraph
    set calls to calls plus 1
end paragraph

main returns override integer begin paragraph
    variable calls as override integer is 0
    evaluate bump with reference to calls
    when (to-upper with s being "nIl") does not equal "NIL" then give 2 end when
    expect calls equals 1
    say "{LITERAL}"
    give calls minus 1
end paragraph
""",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('compiler', 'builder', 'interpreter', 'assembler', 'nilstd'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    llvm = args.llvm == 'ON'
    compiler, builder = args.compiler.resolve(), args.builder.resolve()
    interpreter, assembler = args.interpreter.resolve(), args.assembler.resolve()
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('NY_', 'NIL_'))}
    exe = '.exe' if os.name == 'nt' else ''
    failures = []
    checked = 0

    with tempfile.TemporaryDirectory(prefix='nil release paths ') as directory:
        root = Path(directory).resolve()
        # Only input paths contain these components. The build directory,
        # object name and embedded interpreter cannot account for a match.
        sdk = root / 'private-sdk-sources'
        shutil.copytree(args.nilstd, sdk)

        def run(command, timeout=90):
            result = subprocess.run(command, cwd=project, env=env, capture_output=True,
                                    stdin=subprocess.DEVNULL, timeout=timeout)
            if result.returncode:
                raise AssertionError((command, result.returncode,
                                      result.stdout[-1000:], result.stderr[-2000:]))
            return result.stdout.splitlines()

        def inspect(path, debug=False, execute=None):
            nonlocal checked
            data = path.read_bytes()
            for folder in (src, sdk):
                # Check components rather than separators, which differ in NIL
                # text, LLVM IR and native Windows paths.
                present = folder.name.encode() in data
                if present != debug:
                    issue = 'missing debug path' if debug else 'retained release path'
                    failures.append(f'{language}/{path.name}: {issue} for {folder.name}')
            if LITERAL.encode() not in data:
                failures.append(f'{language}/{path.name}: removed intentional path literal')
            if execute is not None and run(execute) != [LITERAL.encode()]:
                failures.append(f'{language}/{path.name}: changed program output')
            checked += 1

        for language, body in SOURCES.items():
            project = root / language
            src = project / 'private-app-sources'
            src.mkdir(parents=True)
            source = src / ('main.' + language)
            source.write_text(body, encoding='utf-8')
            base = [compiler, '--quiet', '--sdk-path', sdk]
            for debug in (False, True):
                mode = 'debug' if debug else 'release'
                flags = ['--debug-info'] if debug else []
                bundle = project / (mode + exe)
                run([*base, *flags, '--interpreter', interpreter, '-o', bundle, source])
                inspect(bundle, debug, [bundle])
                for fmt in ('text', 'binary'):
                    stem = mode + '-' + fmt
                    module = project / (stem + '.nil')
                    binary = ['--emit-binary-nil'] if fmt == 'binary' else []
                    run([*base, *flags, '--no-bundle', *binary, '-o', module, source])
                    inspect(module, debug, [interpreter, module])
                    if llvm:
                        obj = project / (stem + ('.obj' if os.name == 'nt' else '.o'))
                        ir = project / (stem + '.ll')
                        run([assembler, '--emit-llvm', ir, '-o', obj, module])
                        inspect(obj, debug)
                        inspect(ir, debug)

            # Direct native compilation lowers in memory, without reading the
            # serialized NIL that was just checked. Debug info is NIL-only.
            if llvm:
                native = project / ('direct' + exe)
                run([*base, '--native', '-o', native, source])
                inspect(native, execute=[native])

            manifest = project / 'nil.project.nildata'
            manifest.write_text(f"""nildata 1
object
  schema is "nil.project.v1"
  name is "sample"
  entry is "{source.relative_to(project).as_posix()}"
end object
""", encoding='utf-8')
            # Order matters when a root is repeated. A directory whose
            # name is only a prefix of the source directory cannot match.
            neighbor = project / 'private-app'
            neighbor.mkdir()
            maps = [f'--source-prefix-map={src}=old',
                    f'--source-prefix-map={project}=broad',
                    f'--source-prefix-map={src}=app/src',
                    f'--source-prefix-map={sdk}=framework',
                    f'--source-prefix-map={neighbor}=wrong']
            mapped = project / 'mapped.nil'
            run([*base, *maps, '--debug-info', '--no-bundle', '-o', mapped, source])
            inspect(mapped, execute=[interpreter, mapped])
            data = mapped.read_bytes()
            location = ('app/src/' + source.name).encode()
            if location not in data or b'framework/' not in data:
                failures.append(f'{language}: missing mapped debug file')
            if llvm:
                obj = project / ('mapped.obj' if os.name == 'nt' else 'mapped.o')
                run([assembler, '-o', obj, mapped])
                inspect(obj)
                if location not in obj.read_bytes() or b'framework/' not in obj.read_bytes():
                    failures.append(f'{language}: lost mapped profile sites')

            build = [builder, 'build', '--project', manifest, '--compiler', compiler,
                     '--interpreter', interpreter, '--sdk', sdk]
            for flags in ([], maps):
                run([*build, '--target', 'all' if llvm else 'vm', *flags], timeout=360)
                for name in (['sample', 'sample.native'] if llvm else ['sample']):
                    output = project / 'build' / (name + exe)
                    inspect(output, execute=[output])
                    if (location in output.read_bytes()) != bool(flags):
                        failures.append(f'{language}: stale or missing assertion label in {name}')

            # Invalid mappings must fail without replacing the previous module.
            for value in ('relative=app', f'{src}=', f'{src}=/absolute',
                          f'{src}=in/../out', f'{src}=two//parts', f'{src}=a:b'):
                result = subprocess.run([*base, '--no-bundle', '--source-prefix-map=' + value,
                                         '-o', mapped, source], cwd=project, env=env,
                                        capture_output=True, timeout=30)
                if (not result.returncode or b'--source-prefix-map' not in result.stderr
                        or mapped.read_bytes() != data):
                    raise AssertionError((value, result.returncode, result.stderr[-1000:]))

        broken = project / 'private-app-sources' / 'failure.ny'
        broken.write_text('fn main() -> i32\n    return "invalid"\nend fn\n', encoding='utf-8')
        error = subprocess.run([*base, *maps, '--no-bundle', '-o', mapped, broken],
                               cwd=project, env=env, capture_output=True, timeout=30)
        if (not error.returncode or src.name.encode() not in error.stderr
                or b'app/src/failure.ny' in error.stderr or mapped.read_bytes() != data):
            raise AssertionError(('changed compiler diagnostics or artifact', error.stderr[-1000:]))

    if failures:
        raise AssertionError(f'{len(failures)} path failures in {checked} artifacts:\n' +
                             '\n'.join(failures))
    print(f'Ny and Matrix release paths and debug metadata passed for {checked} artifacts')


if __name__ == '__main__':
    main()
