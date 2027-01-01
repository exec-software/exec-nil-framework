#!/usr/bin/env python3
"""Repeat and reduce checked examples across languages and execution routes."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import annotation, check, fn, show, unit


def graph(bound):
    @fn(annotations=[annotation("test"), annotation("generate", bound, 7)])
    def counterexample(x: "i64", y: "i64") -> "void":
        show(y)
        check(x < 10)

    return unit(counterexample)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('tester', 'compiler', 'interpreter'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('NY_', 'NIL_'))}
    target = 'all' if args.llvm == 'ON' else 'vm'
    routes = ['vm', 'native'] if target == 'all' else ['vm']
    tester, compiler, interpreter = args.tester.resolve(), args.compiler.resolve(), args.interpreter.resolve()
    checks = 0
    with tempfile.TemporaryDirectory(prefix='niltest generated ') as directory:
        work = Path(directory).resolve()

        def write(name, source):
            path = work / name
            path.write_bytes(source.encode() if isinstance(source, str) else source)
            return path

        def run(command, status=0):
            nonlocal checks
            result = subprocess.run(list(map(str, command)), cwd=work, env=env, stdin=subprocess.DEVNULL,
                                    text=True, capture_output=True, timeout=120)
            assert result.returncode == status, (command, status, result)
            checks += 1
            return result.stdout

        def report(source, *flags, status=0, command='run', fmt='json'):
            raw = run([tester, command, '--no-stdlib', '--compiler', compiler, '--interpreter', interpreter,
                       '--format', fmt, *flags, source], status)
            if fmt != 'json':
                return raw
            data = json.loads(raw)
            assert bool(data['errors']) == (status == 2), data
            return data

        ny = write('fail.ny', '''@intrinsic("time.now")
fn current_time() -> i64
end fn
@intrinsic("console.error")
fn notify(message: text) -> void
end fn
@test
@generate(100, 7)
fn counterexample(x: i64, y: i64) -> void
 if x > 20 then
  notify("large input\\n")
 end if
 println(current_time())
 println(y)
 assert.not_equal(x, 0)
 assert.less_than(x, 10)
end fn
@test
fn ordinary() -> void
 assert.true(yes)
end fn
''')
        matrix = write('fail.matrix', '''book testing.generated
@test
@generate(100, 7)
counterexample receives x as number, y as number begin paragraph
 say y
 expect x is less than 10
end paragraph
''')
        hvb = write('fail.hvb', graph(100))
        for source in (matrix, hvb, ny):
            listing = report(source, command='list')['tests']
            test, = [item for item in listing if item['kind'] == 'property']
            assert test['bounds'] == [100, 7], listing
            data = report(source, '--clock-ms', '123', '--target', target, '--jobs', '1', status=1)
            assert data['summary']['failed'] == len(routes), data
            assert data['summary']['passed'] == (len(routes) if source == ny else 0), data
            failures = [case for case in data['tests'] if case['status'] == 'failed']
            assert [case['route'] for case in failures] == routes, data
            details = failures[0]['property']
            assert details['schema'] == 'nil.property.v1' and details['runnerVersion']
            assert details['seed'] == details['trial'] == 0 and details['trialsRun'] == 1, details
            assert details['original'] == [44, 3] and details['inputs'] == [10, 0], details
            assert 1 < details['shrinkAttempts'] <= 64 and details['reduction'] == 'finished', details
            token = details['replay']
            assert token == f"np1.{test['id']}.{target}.123.0.0.100,7.10,0", token
            replay = report(source, '--replay', token, status=1)
            assert replay['clockMs'] == '123' and len(replay['tests']) == len(routes), replay
            for original, case in zip(failures, replay['tests']):
                assert original['property'] == details, original
                assert case['id'] == test['id'] and case['status'] == 'failed', case
                assert case['stdout'].splitlines() == (['123', '0'] if source == ny else ['0']), case
                for field in ('stdout', 'stderr', 'route', 'exitCode'):
                    assert case[field] == original[field], case
                assert 'assertion failed:' in case['stderr'], case
                assert case['property']['replay'] == token and case['property']['shrinkAttempts'] == 0
                assert case['property']['original'] == [10, 0]
        assert '--replay ' + token in report(ny, '--replay', token, fmt='human', status=1)
        assert token in report(ny, '--replay', token, fmt='nildata', status=1)
        no_shrink = report(ny, '--no-shrink', '--test-id', test['id'], status=1)['tests'][0]['property']
        assert no_shrink['inputs'] == [44, 3] and no_shrink['shrinkAttempts'] == 0, no_shrink
        assert '.vm.live.' in no_shrink['replay'], no_shrink
        # Assertions used by reduction must not litter the project directory.
        # Explicit crash diagnostics still take precedence, even on replay.
        assert not list(work.glob('*.nycrash'))
        crash_dir = work / 'case diagnostics'
        crash_dir.mkdir()
        env['NIL_CRASH_DIR'] = str(crash_dir)
        report(ny, '--replay', no_shrink['replay'], status=1)
        assert len(list(crash_dir.glob('*.nycrash'))) == 1
        env.pop('NIL_CRASH_DIR')
        ordinary = write('ordinary.ny', 'test "ordinary"\n assert.true(no)\nend test\n')
        report(ordinary, status=1)
        assert len(list(work.glob('*.nycrash'))) == 1
        # A token binds the location and ordered domains, but is reusable after fixing a body.
        source_text = ny.read_text()
        write(ny.name, source_text.replace('100, 7', '100, 8'))
        assert 'bounds differ' in report(ny, '--replay', token, status=2)['errors'][0]
        write(ny.name, source_text.replace('less_than(x, 10)', 'less_than(x, 100)'))
        assert report(ny, '--replay', token)['summary']['passed'] == len(routes)
        write(ny.name, source_text)
        assert 'unknown test id' in report(matrix, '--replay', token, status=2)['errors'][0]
        for other in (['--test-id', test['id']], ['--target', target], ['--filter', 'counter'],
                      ['--seed', '0'], ['--clock-ms', '123'], ['--trials', '1'], ['--no-shrink']):
            report(ny, '--replay', token, *other, status=2)
        for suffix in ('10,7', '-1,0', '10', '10,', '10,00', '1,0,0', '1,0.extra', '2' * 257):
            report(ny, '--replay', token.rsplit('.', 1)[0] + '.' + suffix, status=2)
        for flags in (['--seed', '4294967296'], ['--seed', '-1'], ['--seed', '01'],
                      ['--trials', '0'], ['--trials', '257'], ['--trials', '1.0'],
                      ['--trials', '1', '--filter', 'ordinary'], ['--no-shrink', '--no-shrink']):
            report(ny, *flags, status=2)
        report(ny, '--seed', '1', command='list', status=2)

        passing = write('pass.ny', '''@test
@generate(100, 7)
fn undo_addition(x: i64, y: i64) -> void
 assert.equal((x + y) - y, x)
 println(x)
 println(y)
end fn
fn main() -> i32
 return 0
end fn
''')
        for trials, values in ((1, [44, 3]), (2, [0, 0]), (3, [99, 6])):
            data = report(passing, '--target', target, '--trials', str(trials))
            for case in data['tests']:
                assert case['property']['trialsRun'] == trials, case
                assert case['property']['inputs'] == values == list(map(int, case['stdout'].split())), case
        emitted = work / 'production.nil'
        run([compiler, '--quiet', '--no-stdlib', '--no-bundle', '-o', emitted, passing])
        assert b'undo_addition' not in emitted.read_bytes() and b'$nil.test' not in emitted.read_bytes()
        default = report(passing)['tests'][0]['property']
        assert default['trialsRun'] == 16 and default['trial'] == 15
        seeded = report(passing, '--seed', '4294967295', '--trials', '4')['tests'][0]['property']
        assert seeded['seed'] == 4294967295 and seeded['trial'] == 3
        replayed = report(passing, '--replay', seeded['replay'])['tests'][0]['property']
        assert replayed['inputs'] == seeded['inputs'] and replayed['trialsRun'] == 1
        assert replayed['replay'] == seeded['replay']

        # Discovery and real test compilation must agree. Never replace a good artifact.
        good = '@test\n@generate(4)\nfn invalid(x: i64) -> void\nend fn\n'
        invalid = [good.replace('(4)', arg) for arg in
                   ('()', '(0)', '(2147483648)', '("4")', '(4.0)', '(limit=4)', '(1,2)',
                    '(1,2,3,4,5,6,7,8,9)', '(4)\n@generate(4)')]
        invalid.extend((good.replace('@test\n', ''), good.replace('i64', 'i32'),
                        good.replace('x: i64', 'x: i64 = 2'), good.replace('void', 'i64'),
                        '@generate(4)\nprintln(1)\n'))
        bad_sources = [write(f'bad{i}.ny', text) for i, text in enumerate(invalid)]
        bad_sources += [write('bad.matrix', matrix.read_text().replace('100, 7', '"100", 7')),
                        write('bad.hvb', graph("100"))]
        for source in bad_sources:
            for flags in (['--test-list'], ['--test', '--no-bundle', '-o', emitted]):
                emitted.write_bytes(b'previous build')
                run([compiler, '--no-stdlib', '--quiet', *flags, source], 1)
                assert emitted.read_bytes() == b'previous build', source
    print(f'{checks} generated test checks passed on {target}')


if __name__ == '__main__':
    main()
