#!/usr/bin/env python3
"""A Ny and Matrix façade must preserve one defining symbol on every route."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


# Packet comes only from the Ny list and advance only from the Matrix list.
# Both paths export select and counter. Joining them must not create duplicate
# function specializations, distinct globals, or false ambiguities.
MODULES = {
    'origin.ny': '''module origin
pub let mut counter: i32 = 40
pub fn advance(x: i32) -> i32
 return counter + x
end fn
pub fn select<T>(chosen: T) -> T
 return chosen
end fn
pub struct Parcel<T>
 item: T
end struct
pub type Packet<T> = Parcel<T>
type Secret = i32
pub fn omitted() -> i32
 return 99
end fn
fn hidden() -> i32
 return 88
end fn
''',
    'left.ny': '''module left
pub use origin.{select, counter, Packet}
''',
    'right.matrix': '''book right
cite advance, select, counter from origin
public Carton of type T means origin::Parcel of T
''',
    'store.ny': '''module store
pub use left::*
pub use right
''',
    'facade.matrix': '''book facade
cite everything from store
''',
}

IMPORTS = {
    'ny': {
        'plain': 'import facade',
        'named': 'import facade::{advance, select, counter, Packet, Carton}',
        'glob': 'import facade::*',
        'alias': 'import facade\nnamespace kit = facade',
    },
    'matrix': {
        'plain': 'read facade',
        'named': 'read advance, select, counter, Packet, Carton from facade',
        'glob': 'read everything from facade',
        'alias': 'read facade as kit',
    },
}


def consumer(language, imports, body):
    if language == 'ny':
        return f'module client\n{imports}\nfn main() -> i32\n{body}\nreturn 0\nend fn\n'
    return (f'book client\n{imports}\nmain returns override integer begin paragraph\n'
            f'{body}\ngive 0\nend paragraph\n')


def program(language, mode):
    prefix = 'kit::' if mode == 'alias' else ''
    qualified = 'facade::' if mode == 'plain' else prefix
    if language == 'ny':
        body = f'''{prefix}counter = {prefix}counter + 1
println({qualified}advance(1))
println({prefix}select(43))
println({qualified}select<i32>(44))
let a = {prefix}Packet<i32> {{ item: 45 }}
let b: {prefix}Carton<i32> = a
println(b.item)'''
    else:
        body = f'''set {prefix}counter to {prefix}counter plus 1
say {qualified}advance with 1
say {prefix}select with 43
say {qualified}select of override integer with 44
value a is build {prefix}Packet of override integer with item being 45
value b as {prefix}Carton of override integer is a
say b.item'''
    return consumer(language, IMPORTS[language][mode], body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--stdlib', type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    harness = Path(__file__).resolve().parents[1] / 'routes/ny_route_matrix.py'
    routes = ('all' if args.llvm == 'ON' else
              'text-interpreter,binary-interpreter,bundle-text,bundle-binary')
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NIL_', 'NY_'))}
    checks = 0

    with tempfile.TemporaryDirectory(prefix='nil-public-exports-') as temporary:
        root = Path(temporary)
        source, binary = root / 'src', root / 'lib'
        source.mkdir()
        binary.mkdir()

        def run(*command, status=0):
            result = subprocess.run(command, cwd=root, env=env, timeout=90,
                                    text=True, capture_output=True, stdin=subprocess.DEVNULL)
            assert result.returncode == status, (command, result.returncode, result.stdout, result.stderr)
            return result

        def reject(library, language, imports, body, name, diagnostic=''):
            nonlocal checks
            path = root / ('reject.' + language)
            path.write_text(consumer(language, imports, body), encoding='utf-8')
            artifact = root / 'protected.nil'
            artifact.write_bytes(b'previous build')
            err = run(compiler, '--quiet', '--no-stdlib', '-I', library, '--no-bundle',
                      '-o', artifact, path, status=1).stderr
            assert name in err and diagnostic in err.lower(), (path.read_text(), err)
            assert artifact.read_bytes() == b'previous build'
            checks += 1

        for file, text in MODULES.items():
            path = source / file
            path.write_text(text, encoding='utf-8')
            run(compiler, '--quiet', '--no-stdlib', '-I', source, '--no-bundle',
                '--emit-library', '--emit-binary-nil', '-o', binary / path.with_suffix('.nil').name, path)

        expected = root / 'expected.stdout'
        expected.write_text('42\n43\n44\n45\n', encoding='utf-8')
        for library in (source, binary):
            if library == binary:
                # Prove the public surface survives complete removal of source.
                for file in MODULES:
                    (source / file).unlink()
            for language, modes in IMPORTS.items():
                for mode in modes:
                    name = f'{library.name}-{language}-{mode}'
                    path = root / f'{name}.{language}'
                    path.write_text(program(language, mode), encoding='utf-8')
                    analysis = run(compiler, '--no-stdlib', '-I', library, '--analyze', path)
                    assert json.loads(analysis.stdout)['success'], analysis
                    run(sys.executable, harness, '--compiler', compiler, '--interpreter', interpreter,
                        '--source', path, '--expected-stdout', expected, '--expected-exit', '0',
                        '--compiler-arg=-I', '--compiler-arg=' + str(library),
                        '--routes', routes, '--strict', '--timeout', '30',
                        '--work-dir', root / (name + '-routes'), '--report-json', root / (name + '.json'))
                    checks += 7 if args.llvm == 'ON' else 5

            reject(library, 'ny', 'import facade', 'println(omitted())', 'omitted')
            reject(library, 'matrix', 'read facade', 'say facade::omitted with nothing', 'omitted')
            reject(library, 'ny', 'import origin', 'let n: origin::Secret = 42', 'Secret', 'private')
            reject(library, 'matrix', 'read origin', 'value n as Secret is 42', 'Secret', 'private')
            reject(library, 'ny', 'import origin', 'println(origin::hidden())', 'hidden', 'private')
            reject(library, 'ny', 'pub use origin::{hidden}', 'println(hidden())', 'hidden')
            reject(library, 'matrix', 'cite Secret from origin', 'value n as Secret is 42', 'Secret')

        # A transparent public alias must not turn a private nominal type
        # into a public constructor, even in containers and callbacks.
        for target in ('Detail', 'array<Detail>', 'fn(Detail) -> i32'):
            reject(source, 'ny', 'struct Detail\n x: i32\nend struct\n' +
                   'pub type Surface = ' + target, 'println(42)', 'Detail', 'private')

        # Use the real prelude, including a generic alias from nil.std.core.
        # A comma in a later Matrix paragraph cannot turn "read prelude" into
        # a selective read. The two language examples should agree exactly.
        prelude_cases = {
            'ny': consumer('ny', 'import prelude\nfn answer() -> IoResult<i32>\n'
                           'return Result.Ok(min_i32(42, 90))\nend fn',
                           'println(answer().unwrap())\nprintln(prelude::max_i32(42, 8))'),
            'matrix': consumer('matrix', 'read prelude',
                               'say min_i32 with 42, 90\nsay prelude::max_i32 with 42, 8'),
        }
        expected.write_text('42\n42\n', encoding='utf-8')
        for language, text in prelude_cases.items():
            path = root / ('core.' + language)
            path.write_text(text, encoding='utf-8')
            run(sys.executable, harness, '--compiler', compiler, '--interpreter', interpreter,
                '--source', path, '--expected-stdout', expected, '--expected-exit', '0',
                '--compiler-arg=-I', '--compiler-arg=' + str(args.stdlib.resolve(strict=True)),
                '--routes', routes, '--strict', '--timeout', '30',
                '--work-dir', root / (language + '-prelude'), '--report-json', root / (language + '.json'))
            checks += 6 if args.llvm == 'ON' else 4

        # Distinct declarations with the same public spelling must be diagnosed.
        # Public imports still participate in the module dependency cycle check.
        for file, text in {
            'a.ny': 'module a\npub fn collide() -> i32\nreturn 1\nend fn\n',
            'b.ny': 'module b\npub fn collide() -> i32\nreturn 2\nend fn\n',
            'both.matrix': 'book both\ncite everything from a\ncite everything from b\n',
            'first.ny': 'module first\npub use second\n',
            'second.ny': 'module second\npub use first\n',
        }.items():
            (source / file).write_text(text, encoding='utf-8')
        reject(source, 'ny', 'import both', 'println(collide())', 'collide', 'ambigu')
        reject(source, 'ny', 'import first', 'println(42)', 'cycle')

    print(f'public export contracts: {checks} checks passed')


if __name__ == '__main__':
    main()
