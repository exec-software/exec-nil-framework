#!/usr/bin/env python3
"""Exercise pattern loops through both source languages and all enabled routes."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
NY = """enum Status
Ready(i32)
Idle
end enum
enum Other
Ready(i32)
end enum
fn main() -> i32
let state: Status = Status.Idle
{statement}
{after}
return 0
end fn
"""
MATRIX = """book rejected-loop
Status begin choice
    when Ready holding override integer
    when Idle
end choice
Other begin choice
    when Ready holding override integer
end choice
main returns override integer begin paragraph
value state as Status is Status.Idle
{statement}
{after}
give 0
end paragraph
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NIL_', 'NY_'))}
    routes = 'all' if args.llvm == 'ON' else 'text-interpreter,binary-interpreter,bundle-text,bundle-binary'
    fixture = ROOT / 'tests/language/pattern-loop'
    with tempfile.TemporaryDirectory(prefix='nil-pattern-loop-') as directory:
        work = Path(directory)
        for language in ('ny', 'matrix'):
            # The producer mutates a counter, including on the final mismatch.
            # The fixture also shadows a name and falls through a nested switch.
            subprocess.run([
                sys.executable, ROOT / 'tests/routes/ny_route_matrix.py',
                '--compiler', compiler, '--interpreter', args.interpreter.resolve(),
                '--source', fixture.with_suffix('.' + language),
                '--expected-stdout', fixture.with_suffix('.stdout'), '--expected-exit', '0',
                '--compiler-arg=-I', '--compiler-arg=' + str(ROOT / 'nilstd/src'),
                '--routes', routes, '--work-dir', work / ('routes-' + language), '--strict',
            ], cwd=work, env=env, check=True, timeout=90)

        def reject(language, head, message, after='', syntax=False, full_statement=False):
            template = NY if language == 'ny' else MATRIX
            source = work / ('rejected.' + language)
            if full_statement:
                statement = head
            elif language == 'ny':
                statement = f'while let {head}\n    break\nend while'
            else:
                statement = f'repeat while value {head}\n    stop repeating\nend repeat'
            source.write_text(template.format(statement=statement, after=after), encoding='utf-8')
            output = work / 'protected.nil'
            output.write_bytes(b'prior artifact')
            for flags in ([], ['--no-typecheck']):
                result = subprocess.run([compiler, '--quiet', '--no-stdlib', '--no-bundle', *flags,
                                         '-o', output, source], cwd=work, env=env,
                                        capture_output=True, text=True, timeout=15)
                # Diagnostic continuation can report a different error first
                # (e.g. the missing local at lowering time). Either way the
                # previously built program must survive a failed compile.
                assert result.returncode == 1 and result.stderr, (head, flags, result)
                if not flags or syntax:
                    assert message in result.stderr, (head, flags, result)
                assert output.read_bytes() == b'prior artifact', head
            if not syntax:
                result = subprocess.run([compiler, '--no-stdlib', '--analyze', source], cwd=work, env=env,
                                        capture_output=True, text=True, timeout=15)
                assert result.returncode == 1, (head, result)
                analysis = json.loads(result.stdout)
                assert not analysis['success'] and any(
                    d['severity'] == 'error' and message in d['message']
                    for d in analysis['diagnostics']), (head, analysis)

        for language, binding, separator, tail in (
                ('ny', '(item)', ' = ', 'println(item)'),
                ('matrix', ' holding item', ' is ', 'say item')):
            suffix = binding + separator + 'state'
            reject(language, 'Status.Ready' + suffix, 'Undefined identifier', after=tail)
            reject(language, 'Other.Ready' + suffix, 'does not match target type')
            reject(language, 'Status.Missing' + suffix, 'Unknown variant')
            reject(language, 'Status.Idle' + suffix, 'has no payload to bind')
            reject(language, 'Status.Ready' + binding + separator + '42', 'does not match target type')
            reject(language, 'Ready' + suffix, 'qualified variant', syntax=True)
            reject(language, 'item' + separator + 'state', 'qualified variant', syntax=True)
            reject(language, 'Status.Ready' + binding + ' state', 'after the loop pattern', syntax=True)
        reject('ny', 'Status.Ready(a, b) = state', 'qualified variant', syntax=True)
        reject('matrix', 'Status.Ready holding is state', 'payload name', syntax=True)
        reject('ny', 'match state\nStatus.Idle(item) -> println(item)\nend match',
               'has no payload to bind', full_statement=True)
        reject('matrix', 'consider state\nwhen Status.Idle holding item then say item\nend consider',
               'has no payload to bind', full_statement=True)
        reject('ny', 'while let Status.Ready(_) = state\nprintln(_)\nend while',
               'Undefined identifier', full_statement=True)
        reject('matrix', 'repeat while value Status.Ready holding _ is state\nsay _\nend repeat',
               'Undefined identifier', full_statement=True)
        print('Pattern loops passed both languages, route checks and diagnostic checks.')


if __name__ == '__main__':
    main()
