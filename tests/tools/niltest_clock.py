#!/usr/bin/env python3
"""Check fixed test wall time across discovery, compiled SDK code and execution routes."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for tool in ('tester', 'compiler', 'interpreter'):
        parser.add_argument('--' + tool, type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    tester, compiler, interpreter = args.tester.resolve(), args.compiler.resolve(), args.interpreter.resolve()
    repository = Path(__file__).resolve().parents[2]
    environment = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    routes = ['vm', 'native'] if args.llvm == 'ON' else ['vm']
    target = 'all' if args.llvm == 'ON' else 'vm'
    maximum = '9223372036854775807'
    checks = 0

    with tempfile.TemporaryDirectory(prefix='niltest-clock-') as directory:
        work = Path(directory).resolve(strict=True)

        def write(name, content):
            path = work / name
            path.write_text(content, encoding='utf-8')
            return path

        def run(command, status=0):
            nonlocal checks
            result = subprocess.run(list(map(str, command)), cwd=work, env=environment,
                                    stdin=subprocess.DEVNULL, text=True, capture_output=True, timeout=120)
            assert result.returncode == status, (command, result.returncode, result.stdout, result.stderr)
            checks += 1
            return result

        def report(source, *flags, command='run', status=0, sdk=False):
            imports = ['--sdk-path', repository] if sdk else ['--no-stdlib']
            result = run([tester, command, '--format', 'json', '--compiler', compiler,
                          '--interpreter', interpreter, '--target', target, *imports, *flags, source], status)
            data = json.loads(result.stdout)
            if command == 'run' and status != 2:
                assert not data['errors'], data
                assert sorted(case['route'] for case in data['tests']) == sorted(routes), data
                if status == 0:
                    assert all(case['status'] == 'passed' and case['exitCode'] == 77
                               for case in data['tests']), data
            return data

        direct = write('direct.ny', '''@intrinsic("time.now")
fn clock() -> i64
end fn
@interop("std_time")
fn now() -> i64
end fn
test "both clock providers"
    println(clock())
    println(now())
end test
fn main() -> i32
    println(clock())
    return 0
end fn
''')
        matrix = write('wall.matrix', '''book wall
sample begin test
    say now in milliseconds
end test
''')
        sdk = write('sdk.ny', '''import nil.std.datetime.std_time
fn read_clock() -> i64
    return nil::std::datetime::now()
end fn
test "library clock"
    let tick = nil::std::datetime::monotonic_milliseconds()
    println(read_clock())
    nil::std::datetime::sleep(40)
    println(read_clock())
    assert.greater_than(nil::std::datetime::monotonic_milliseconds(), tick)
end test
''')
        base = [compiler, '--quiet', '--no-stdlib']
        original = json.loads(run([*base, '--test-list', direct]).stdout)
        selected = original['tests'][0]['id']
        for value in ('0', maximum):
            fixed = ['--test-clock-ms', value]
            assert json.loads(run([*base, '--test-list', *fixed, direct]).stdout) == original
            discovery = report(direct, '--clock-ms', value, command='list')
            assert discovery['tests'] == original['tests'] and discovery['clockMs'] == value, discovery
            # A serialized test keeps its fixed value when run outside niltest.
            artifact = work / ('clock-' + value + '.nil')
            run([*base, '--test', *fixed, '--no-bundle', '--emit-binary-nil', '-o', artifact, direct])
            output = run([interpreter, '--no-ai', artifact, '--', selected], 77)
            assert output.stdout.splitlines() == [value, value], output

        for source, value, reads in ((direct, '0', 2), (matrix, '1710000000123', 1), (sdk, maximum, 2)):
            data = report(source, '--clock-ms', value, sdk=source == sdk)
            assert data['clockMs'] == value, data
            for case in data['tests']:
                assert case['stdout'].splitlines() == [value] * reads, case

        # Two tests of the same source can disagree on wall time without
        # sharing state in the environment, source tree or host clock.
        with ThreadPoolExecutor(max_workers=2) as pool:
            concurrent = {n: pool.submit(report, direct, '--clock-ms', n) for n in ('17', '29')}
            for n, future in concurrent.items():
                for case in future.result()['tests']:
                    assert case['stdout'].splitlines() == [n, n], case

        # A subsequent unconfigured build reads Unix wall time again. Allow for
        # host clock granularity without assuming a particular build duration.
        start = time.time_ns() // 1_000_000
        live = report(sdk, sdk=True)
        finish = time.time_ns() // 1_000_000
        assert 'clockMs' not in live, live
        for case in live['tests']:
            before, after = map(int, case['stdout'].splitlines())
            assert start - 1000 <= before < after <= finish + 1000, case
        production = work / 'production.nil'
        run([*base, '--no-bundle', '-o', production, direct])
        assert 'TIME_NOW' in production.read_text(encoding='utf-8')

        deadline = write('deadline.matrix', '''book deadline
bounded begin test
    say now in milliseconds
    sleep for 5000 milliseconds
end test
''')
        timed = report(deadline, '--clock-ms', '0', '--timeout', '0.2', status=1)
        assert all(case['timedOut'] and case['status'] == 'timeout' for case in timed['tests']), timed

        # Narrow interop results can look like i64 at a call site. Invalid
        # declarations must fail both discovery and compilation before rewriting.
        for provider in ('@intrinsic("time.now")', '@interop("std_time")'):
            bad = write('wrong.ny', provider + '\nfn now() -> i32\nend fn\ntest "bad"\n println(now())\nend test\n')
            for mode in (['--test-list'], ['--test', '--no-bundle', '-o', work / 'wrong.nil']):
                result = run([*base, *mode, '--test-clock-ms', '0', bad], 1)
                assert '--test-clock-ms' in result.stderr and '() -> i64' in result.stderr, result
            failed = report(bad, '--clock-ms', '0', command='list', status=2)
            assert not failed['tests'] and '--test-clock-ms' in str(failed['errors']), failed

        for value in ('', '00', '01', '-0', '+1', ' 1', '1 ', '0x10', '1.0', '1e3', '9223372036854775808'):
            assert '--test-clock-ms' in run([*base, '--test-list', '--test-clock-ms', value, direct], 1).stderr
            assert 'clock' in run([tester, 'run', '--clock-ms', value, direct], 2).stderr
        for flags in (['--test-list', direct, '--test-clock-ms'],
                      ['--test-list', '--test-clock-ms', '0', '--test-clock-ms', '1', direct],
                      ['--no-bundle', '--test-clock-ms', '0', '-o', work / 'invalid.nil', direct]):
            assert '--test-clock-ms' in run([*base, *flags], 1).stderr
        assert '--clock-ms' in run([tester, 'run', '--clock-ms', '0', '--clock-ms', '1', direct], 2).stderr

    print(f'niltest clock: {checks} checks passed on {", ".join(routes)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
