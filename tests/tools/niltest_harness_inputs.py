#!/usr/bin/env python3
"""Check generated test inputs at the executable boundary, without the niltest runner."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


SOURCE = '''fn initialize() -> i32
 println("initialized")
 return 41
end fn
let state: i32 = initialize()

@test
fn ordinary() -> void
 println(state)
end fn

@test
@generate(1, 2, 3, 4, 5, 6, 7, 2147483647)
fn wide(p0: i64, p1: i64, p2: i64, p3: i64, p4: i64, p5: i64, p6: i64, p7: i64) -> void
 println(p0)
 println(p1)
 println(p2)
 println(p3)
 println(p4)
 println(p5)
 println(p6)
 println(p7)
end fn
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    compiler, interpreter = args.compiler.resolve(), args.interpreter.resolve()
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('NY_', 'NIL_'))}
    checks = 0
    with tempfile.TemporaryDirectory(prefix='niltest-inputs-') as directory:
        work = Path(directory).resolve(strict=True)

        def run(command, status=0):
            nonlocal checks
            result = subprocess.run(list(map(str, command)), cwd=work, env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True,
                                    text=True, timeout=120)
            assert result.returncode == status, result
            checks += 1
            return result

        source = work / 'inputs.ny'
        source.write_text(SOURCE, encoding='utf-8', newline='\n')
        base = [compiler, '--quiet', '--no-stdlib']
        manifest = json.loads(run([*base, '--test-list', source]).stdout)
        cases = {case['name']: case for case in manifest['tests']}
        assert set(cases) == {'ordinary', 'wide'}, manifest
        assert cases['ordinary']['kind'] == 'unit' and 'bounds' not in cases['ordinary'], manifest
        bounds = [1, 2, 3, 4, 5, 6, 7, 2147483647]
        assert cases['wide']['kind'] == 'property' and cases['wide']['bounds'] == bounds, manifest
        ordinary, wide = cases['ordinary']['id'], cases['wide']['id']
        upper = [str(bound - 1) for bound in bounds]
        invalid = [[], ['unknown'], ['unknown', *upper], [ordinary, '0'],
                   [wide], [wide, *upper[:-1]], [wide, *upper, '0']]
        # Every bound is exclusive. A failure at the last slot must still
        # precede any user initialization, even after seven valid inputs.
        for index, bound in enumerate(bounds):
            values = upper.copy()
            values[index] = str(bound)
            invalid.append([wide, *values])
        for value in ('', '00', '01', '-0', '-1', '+1', ' 1', '1 ', '1\n', '1.0',
                      '1e1', '0x1', '1a', '\u0661', '9999999999', '10000000000', '1' * 256):
            invalid.append([wide, *upper[:-1], value])

        routes = {'text': ['--no-bundle'], 'binary': ['--no-bundle', '--emit-binary-nil'],
                  'bundle': ['--interpreter', interpreter, '--bundle-strict-bounds']}
        if args.llvm == 'ON':
            routes['native'] = ['--native']
        for route, flags in routes.items():
            loose = route in ('text', 'binary')
            suffix = '.nil' if loose else '.exe' if os.name == 'nt' else ''
            artifact = work / ('inputs-' + route + suffix)
            run([*base, '--test', *flags, '-o', artifact, source])
            command = [interpreter, '--no-ai', '--strict-bounds', artifact, '--'] if loose else [artifact]
            result = run([*command, ordinary], 77)
            assert result.stdout == 'initialized\n41\n', result
            for values in (['0'] * 8, upper):
                result = run([*command, wide, *values], 77)
                assert result.stdout.splitlines() == ['initialized', *values], result
            for selection in invalid:
                result = run([*command, *selection], 2)
                assert result.stdout == '' and 'niltest:' in result.stderr, result
    print(f'niltest direct harness inputs: {checks} checks passed')


if __name__ == '__main__':
    main()
