#!/usr/bin/env python3
"""Check bounded records in Ny, Matrix, Hivemind and mixed import graphs."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
EXPECTED = '0\n4096\n-5\nnone\n0\n4096\nnone\n'

NY_TYPES = '''module sizes
import nil.std.core
@range(0, 4096, "try_length")
pub struct ObjectLength
    amount: i64
end struct
@range(-5, -1)
pub struct Offset
    amount: i64
end struct
'''

NY_CLIENT = '''fn inspect_length(x: i64) -> void
    match try_length(x)
        Option.Some(item) -> println(item.amount)
        Option.None -> println("none")
    end match
end fn
fn main() -> i32
    let maximum: i64 = 4096
    let zero = ObjectLength { amount: 0 }
    let full = ObjectLength { amount: maximum }
    let offset = Offset { amount: -5 }
    println(zero.amount)
    println(full.amount)
    println(offset.amount)
    inspect_length(-1)
    inspect_length(0)
    inspect_length(4096)
    inspect_length(4097)
    return 0
end fn
'''

MATRIX_TYPES = '''book sizes
read everything from nil.std.core
note range with 0, 4096, "try_length"
public ObjectLength begin record
    field amount as number
end record
note range with negative 5, negative 1
public Offset begin record
    field amount as number
end record
'''

MATRIX_CLIENT = '''inspect-length receives x as number begin paragraph
    consider try_length with x
        when Option.Some holding item then say item.amount
        when Option.None then say "none"
    end consider
end paragraph
main returns override integer begin paragraph
    value upper-limit as number is 4096
    value empty-size is build ObjectLength with amount being 0
    value full-size is build ObjectLength with amount being upper-limit
    value shift is build Offset with amount being negative 5
    say empty-size.amount
    say full-size.amount
    say shift.amount
    evaluate inspect-length with negative 1
    evaluate inspect-length with 0
    evaluate inspect-length with 4096
    evaluate inspect-length with 4097
    give 0
end paragraph
'''


def graph(*, imported=False, first=0):
    from hive import annotation, branch, call, fn, link, module, record, show, struct, unit
    from hive.hvb import decorate

    @fn
    def inspect_length(x: 'i64') -> None:
        picked = call('try_length', x)
        branch(picked.method('is_some'), lambda: show(picked.method('unwrap').field('amount')),
               lambda: show('none'))

    @fn
    def main() -> 'i32':
        # Hivemind materializes constants as immutable graph temporaries.
        show(struct('ObjectLength', amount=first).field('amount'))
        show(struct('ObjectLength', amount=4096).field('amount'))
        show(struct('Offset', amount=-5).field('amount'))
        for candidate in (-1, 0, 4096, 4097):
            inspect_length(candidate)
        return 0

    types = (link('sizes', glob=True),) if imported else (
        decorate(record('ObjectLength', amount='i64'), annotation('range', 0, 4096, 'try_length')),
        decorate(record('Offset', amount='i64'), annotation('range', -5, -1)),
    )
    return unit(module('client' if imported else 'sizes'), link('nil.std.core', glob=True),
                *types, inspect_length, main)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    parser.add_argument('--sdk', type=Path, default=ROOT, help='framework checkout or installed SDK')
    args = parser.parse_args()
    sdk = args.sdk.resolve(strict=True)
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    sys.path.insert(0, str(sdk / 'hive.zip' if (sdk / 'hive.zip').is_file() else sdk))
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith(('NIL_', 'NY_'))}
    checks = 0

    with tempfile.TemporaryDirectory(prefix='nil ranges ') as temp:
        root = Path(temp).resolve()

        def write(name, body):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body.encode('utf-8') if isinstance(body, str) else body)
            return path

        def run(*command, status=0):
            nonlocal checks
            result = subprocess.run(command, cwd=root, env=env, text=True, stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=120)
            assert result.returncode == status, (command, result.returncode, result.stderr, result.stdout[:500])
            checks += 1
            return result

        def routes(source, expected=EXPECTED):
            base = [compiler, '--quiet', '--sdk-path', sdk, '-I', source.parent, source]
            artifact = source.with_suffix('.nil')
            run(*base, '--no-bundle', '--emit-binary-nil', '-o', artifact)
            vm = run(interpreter, '--no-ai', '--strict-bounds', artifact)
            assert vm.stdout == expected and not vm.stderr, (source, vm)
            if args.llvm == 'ON':
                binary = source.with_suffix('.exe' if os.name == 'nt' else '.native')
                run(*base, '--native', '-o', binary)
                native = run(binary)
                assert (native.stdout, native.stderr) == (vm.stdout, vm.stderr), (source, native)

        def reject(source, marker, *flags):
            base = [compiler, '--sdk-path', sdk, '-I', source.parent, *flags, source]
            report = json.loads(run(*base, '--analyze', status=1).stdout)
            assert not report['success'] and any(
                d['severity'] == 'error' and marker in d['message'].lower()
                for d in report['diagnostics']), (source, report['diagnostics'])
            artifact = write('previous.nil', b'previous build')
            bad = run(*base, '--quiet', '--no-bundle', '--no-typecheck', '-o', artifact, status=1)
            assert marker in bad.stderr.lower(), (source, bad.stderr)
            assert artifact.read_bytes() == b'previous build', source

        ny, matrix = NY_TYPES + NY_CLIENT, MATRIX_TYPES + MATRIX_CLIENT
        for source in (write('ny/app.ny', ny), write('matrix/app.matrix', matrix),
                       write('graph/app.hvb', graph())):
            routes(source)
            report = json.loads(run(compiler, '--sdk-path', sdk, '--analyze', source).stdout)
            bounds = [[(a['kind'], a['value']) for a in annotation['parsed_arguments']]
                      for annotation in report['reflection']['annotations']
                      if annotation['name'] == 'range']
            assert [('integer', '0'), ('integer', '4096'), ('text', 'try_length')] in bounds, bounds
            assert [('integer', '-5'), ('integer', '-1')] in bounds, bounds
            reject(source, '--no-refinements', '--no-refinements')

        # Each imported helper must have its record's visibility and module.
        write('from-ny/sizes.ny', NY_TYPES)
        routes(write('from-ny/client.matrix', 'book client\nread everything from nil.std.core\n'
                     'read everything from sizes\n' + MATRIX_CLIENT))
        routes(write('from-ny/graph.hvb', graph(imported=True)))
        write('from-matrix/sizes.matrix', MATRIX_TYPES)
        routes(write('from-matrix/client.ny', 'module client\nimport nil.std.core\n'
                     'import sizes::*\n' + NY_CLIENT))

        # Keep alias resolution and library interface checks on the execution
        # routes. A stale callee spelling can check but emit CALL <alias>.
        provider = write('library/sizes.ny', NY_TYPES + 'pub type Size = ObjectLength\n')
        write('library/api.ny', 'module api\npub use sizes::{Size, ObjectLength}\n')
        alias_client = write('library/client.ny', '''module client
import nil.std.core
import sizes
import api
namespace limits = sizes
fn main() -> i32
    let first = limits::Size(37)
    let second = api::Size(4096)
    let third = limits::ObjectLength(0)
    println(first.amount)
    println(second.amount)
    println(third.amount)
    match sizes::try_length(1)
        Option.Some(item) -> println(item.amount)
        Option.None -> println("unexpected")
    end match
    return 0
end fn
''')
        for library in (False, True):
            if library:
                run(compiler, '--quiet', '--sdk-path', sdk, '--no-bundle', '--emit-library',
                    '--emit-binary-nil', provider, '-o', provider.with_suffix('.nil'))
                provider.unlink()
            routes(alias_client, '37\n4096\n0\n1\n')
            reject(alias_client, '--no-refinements', '--no-refinements')
            reject(write('library/invalid.ny', alias_client.read_text().replace('Size(37)', 'Size(4097)')),
                   'outside the range')

        # Test both the signed metadata parser and the emitted comparisons.
        # Passing a call to the helper must evaluate its argument only once.
        routes(write('endpoints.ny', '''import nil.std.core.option
@range(-9223372036854775808, -9223372036854775808, "try_min")
struct Minimum
    amount: i64
end struct
@range(9223372036854775807, 9223372036854775807, "try_max")
struct Maximum
    amount: i64
end struct
fn candidate() -> i64
    println("once")
    return -9223372036854775808
end fn
fn main() -> i32
    let lower = Minimum(-9223372036854775808)
    let upper = Maximum { amount: 9223372036854775807 }
    println(lower.amount)
    println(upper.amount)
    match try_min(candidate())
        Option.Some(item) -> println(item.amount)
        Option.None -> println("unexpected")
    end match
    match try_min(-9223372036854775807)
        Option.Some(item) -> println(item.amount)
        Option.None -> println("above")
    end match
    match try_max(9223372036854775807)
        Option.Some(item) -> println(item.amount)
        Option.None -> println("unexpected")
    end match
    match try_max(9223372036854775806)
        Option.Some(item) -> println(item.amount)
        Option.None -> println("below")
    end match
    return 0
end fn
'''), '-9223372036854775808\n9223372036854775807\nonce\n-9223372036854775808\n'
             'above\n9223372036854775807\nbelow\n')

        short = NY_TYPES + 'fn main() -> i32\n    return 0\nend fn\n'
        reject(write('conflict.ny', short + 'fn try_length() -> i64\n    return 0\nend fn\n'),
               'duplicate declaration')
        reject(write('no-option.ny', short.replace('import nil.std.core', '')), 'requires option',
               '--no-stdlib')
        reject(write('wrong-option.ny', short.replace('    return 0',
                     '    let invalid: Option<ObjectLength> = Option.Some(7)\n    return 0')), 'type')

        for wrong in (-1, 4097):
            literal = 'negative 1' if wrong == -1 else str(wrong)
            reject(write('bad.ny', ny.replace('amount: 0', f'amount: {wrong}')), 'range')
            reject(write('bad.matrix', matrix.replace('amount being 0', f'amount being {literal}')), 'range')
            reject(write('bad.hvb', graph(first=wrong)), 'range')
    print(f'{checks} refinement frontend checks passed (LLVM {args.llvm})')


if __name__ == '__main__':
    main()
