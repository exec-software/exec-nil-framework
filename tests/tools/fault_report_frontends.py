#!/usr/bin/env python3
"""Compare typed fault reports with the strict VM and native execution."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
FAULT = 'ledger::Problem'

NY_PROVIDER = '''module ledger
pub struct Problem
    code: i64
end struct
pub fn load_item() -> void
    raise Problem { code: 23 }
end fn
'''

MATRIX_PROVIDER = '''book ledger
public Problem begin record
    field code as number
end record
public load_item begin paragraph
    raise Problem with code being 23
end paragraph
'''


def ny_client(handled):
    body = '''    attempt
        relay()
    fault Problem as problem
        println(problem.code)
    end attempt''' if handled else '    relay()'
    return f'''fn relay() -> void
    attempt
        load_item()
    fault as token
        raise token
    recover
        println("cleanup")
    end attempt
end fn
fn main() -> i32
{body}
    return 0
end fn
'''


def matrix_client(handled):
    body = '''    attempt
        evaluate relay with nothing
    caught Problem as problem
        say problem.code
    end attempt''' if handled else '    evaluate relay with nothing'
    return f'''relay begin paragraph
    attempt
        evaluate load_item with nothing
    caught anything as token
        raise token again
    always
        say "cleanup"
    end attempt
end paragraph
main returns override integer begin paragraph
{body}
    give 0
end paragraph
'''


def graph(handled, imported=False):
    from hive import attempt, fn, invoke, link, module, raise_, record, rethrow, show, struct, unit

    @fn
    def load_item() -> None:
        raise_(struct('Problem', code=23))

    @fn
    def relay() -> None:
        attempt(lambda: invoke('load_item'), [(None, lambda token: rethrow())],
                cleanup=lambda: show('cleanup'))

    @fn
    def main() -> 'i32':
        if handled:
            attempt(relay, [('Problem', lambda problem: show(problem.field('code')))])
        else:
            relay()
        return 0

    provider = ((module('client'), link('ledger', glob=True)) if imported else
                (module('ledger'), record('Problem', code='i64'), load_item))
    return unit(*provider, relay, main)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--sdk', type=Path, default=ROOT)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    sdk = args.sdk.resolve(strict=True)
    sys.path.insert(0, str(sdk / 'hive.zip' if (sdk / 'hive.zip').is_file() else sdk))
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('NIL_', 'NY_'))}
    checks = 0

    with tempfile.TemporaryDirectory(prefix='nil faults ') as temp:
        root = Path(temp).resolve()

        def write(name, body):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body if isinstance(body, bytes) else body.encode('utf-8'))
            return path

        def run(*command, status=0):
            nonlocal checks
            result = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                    text=True, capture_output=True, timeout=120)
            assert result.returncode == status, (result.args, result.returncode, result.stderr, result.stdout[:500])
            checks += 1
            return result

        def verify(source, handled, module='ledger'):
            base = [compiler, '--no-stdlib', '--sdk-path', sdk, '-I', source.parent, source]
            report = json.loads(run(*base, '--faults').stdout)
            assert report['schema'] == 'nil.faults.v1', report
            entries = {row['name']: row for row in report['functions']}
            # The inner opaque rethrow retains the original nominal type. Only
            # the outer typed handler removes it from the caller's summary.
            for name in ('ledger__load_item', module + '__relay', 'main'):
                row = entries[name]
                expected = [] if handled and name == 'main' else [FAULT]
                assert row['complete'] is True and row['unknownCalls'] == [], (source, row)
                assert row['escapes'] == expected, (source, row)

            artifact = source.with_suffix('.nil')
            run(*base, '--quiet', '--no-bundle', '--emit-binary-nil', '-o', artifact)
            status = 0 if handled else 1
            vm = run(interpreter, '--no-ai', '--strict-bounds', artifact, status=status)
            if handled:
                assert (vm.stdout, vm.stderr) == ('cleanup\n23\n', ''), vm
            else:
                assert vm.stdout == 'cleanup\n', vm
                error = re.fullmatch(r'Ny uncaught fault: (\S+) at line \d+\n', vm.stderr)
                assert error and [error.group(1)] == entries['main']['escapes'], vm
            if args.llvm == 'ON':
                binary = source.with_suffix('.exe' if os.name == 'nt' else '.native')
                run(*base, '--quiet', '--native', '-o', binary)
                native = run(binary, status=status)
                assert (native.stdout, native.stderr) == (vm.stdout, vm.stderr), (source, native, vm)

        for handled in (True, False):
            folder = 'caught/' if handled else 'uncaught/'
            verify(write(folder + 'ny.ny', NY_PROVIDER + ny_client(handled)), handled)
            verify(write(folder + 'matrix.matrix', MATRIX_PROVIDER + matrix_client(handled)), handled)
            verify(write(folder + 'graph.hvb', graph(handled)), handled)

        write('from-ny/ledger.ny', NY_PROVIDER)
        verify(write('from-ny/app.matrix', 'book client\nread everything from ledger\n'
                     + matrix_client(True)), True, 'client')
        verify(write('from-ny/graph.hvb', graph(False, imported=True)), False, 'client')
        write('from-matrix/ledger.matrix', MATRIX_PROVIDER)
        verify(write('from-matrix/app.ny', 'module client\nimport ledger::*\n' + ny_client(False)),
               False, 'client')

    print(f'{checks} fault report frontend checks passed (LLVM {args.llvm})')


if __name__ == '__main__':
    main()
