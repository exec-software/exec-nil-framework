#!/usr/bin/env python3
"""Check the typed faults that can escape each lowered function, without executing it."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


FIXTURES = Path(__file__).resolve().parents[1] / 'language'

PROPAGATION = '''struct Problem
    code: i32
end struct
struct Other
    code: i32
end struct

fn choose(flag: bool) -> i32
    if flag then
        raise Problem { code: 1 }
    end if
    raise Other { code: 2 }
    return -1
end fn

fn guarded(flag: bool) -> i32
    attempt
        raise Problem { code: 3 }
    fault Problem as original when flag
        return original.code
    end attempt
    return -1
end fn

fn guarded_fallback(flag: bool) -> i32
    attempt
        raise Problem { code: 4 }
    fault Problem as original when flag
        return original.code
    fault Problem as fallback
        return fallback.code
    end attempt
    return -1
end fn

fn guard(flag: bool) -> bool
    if flag then
        raise Other { code: 5 }
    end if
    return false
end fn

fn guard_raises(flag: bool) -> i32
    attempt
        raise Problem { code: 6 }
    fault Problem as original when guard(flag)
        return original.code
    fault as fallback
        return 0
    end attempt
    return -1
end fn

fn handler_raises() -> i32
    attempt
        raise Problem { code: 7 }
    fault Problem as original
        raise Other { code: original.code }
    fault Other as sibling
        return sibling.code
    end attempt
    return -1
end fn

fn filtered_rethrow(flag: bool) -> i32
    attempt
        return choose(flag)
    fault Other as handled
        return handled.code
    fault as retained
        attempt
            raise retained
        fault Problem as first
            println(first.code)
        end attempt
        raise retained
    end attempt
    return -1
end fn

fn cycle_a(depth: i32) -> i32
    if depth > 0 then
        return cycle_b(depth - 1)
    end if
    raise Problem { code: 8 }
    return -1
end fn

fn cycle_b(depth: i32) -> i32
    if depth > 0 then
        return cycle_a(depth - 1)
    end if
    raise Other { code: 9 }
    return -1
end fn

fn main() -> i32
    attempt
        return cycle_a(2)
    fault Problem as selected
        return selected.code
    end attempt
    return 0
end fn
'''

INDIRECT = '''struct Known
    code: i32
end struct
fn price(x: i64) -> i64
    return x + 1
end fn
fn caller(callback: fn(i64) -> i64, flag: bool) -> i64
    if flag then
        raise Known { code: 1 }
    end if
    return callback(8)
end fn
fn main() -> i32
    println(caller(price, false))
    return 0
end fn
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    compiler = parser.parse_args().compiler.resolve(strict=True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('NIL_', 'NY_'))}
    checks = 0

    with tempfile.TemporaryDirectory(prefix='nil fault report ') as directory:
        work = Path(directory).resolve()

        def write(name, source):
            path = work / (name + '.ny')
            path.write_bytes(source.encode('utf-8'))
            return path

        def invoke(source, *flags):
            return subprocess.run([compiler, '--no-stdlib', '--faults', *flags, source], cwd=work,
                                  env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)

        def check(source, expected, incomplete=()):
            nonlocal checks
            first = invoke(source)
            assert first.returncode == 0, (source, first.stderr, first.stdout[:500])
            second = invoke(source)
            assert second.returncode == 0 and first.stdout == second.stdout, (source, second)
            report = json.loads(first.stdout)
            assert report['schema'] == 'nil.faults.v1', report
            by_name = {row['name']: row for row in report['functions']}
            assert len(by_name) == len(report['functions']), report
            for name, escapes in expected.items():
                assert name in by_name, (source, name, list(by_name))
                row = by_name[name]
                assert row['escapes'] == escapes, (source, name, row, escapes)
                assert [e['type'] for e in row['exitSites']] == escapes, row
                assert all(e['function'] == name and e['line'] >= 0 for e in row['exitSites']), row
                assert row['complete'] is (name not in incomplete), row
                assert isinstance(row['unknownCalls'], list), row
                assert bool(row['unknownCalls']) == (name in incomplete), row
                checks += 1

        def fixture(name):
            return write(name, (FIXTURES / (name + '.ny')).read_text(encoding='utf-8'))

        # Handlers do not catch new faults raised by sibling guards or bodies.
        # Only faults remaining after earlier filters can reach a catch-all.
        program = write('propagation', PROPAGATION)
        both = ['Other', 'Problem']
        check(program, {
            'choose': both,
            'guarded': ['Problem'],
            'guarded_fallback': [],
            'guard': ['Other'],
            'guard_raises': ['Other'],
            'handler_raises': ['Other'],
            'filtered_rethrow': ['Problem'],
            'cycle_a': both,
            'cycle_b': both,
            'main': ['Other'],
        })

        # Reuse the execution fixtures so the static summary must agree with
        # the existing cleanup, exact nominal identity and startup contracts.
        check(fixture('fault-control-flow'), {
            'recursive': ['Problem'],
            'void_chain': ['Problem'],
            'return_replaced_by_fault': ['Other'],
            'fault_replaced_by_return': [],
            'fault_replaced_by_fault': ['Other'],
            'handler_return': [],
            'main': [],
        })
        check(fixture('fault-nominal-identity'), {
            'left__fail': ['left::Problem'],
            'right__fail': ['right::Problem'],
            'generic__fail__i32': ['generic::Problem<i32>'],
            'main': [],
        })
        startup = (FIXTURES / 'fault-global-initializer.ny').read_text(encoding='utf-8')
        startup += '''struct Unrelated
    code: i32
end struct
fn unused() -> void
    raise Unrelated { code: 42 }
end fn
'''
        check(write('startup', startup), {
            'unused': ['Unrelated'],
            'load_configuration': ['StartupFault'],
            '__globals_init__': ['StartupFault'],
            'main': ['StartupFault'],
        })
        check(fixture('fault-uncaught'), {'main': ['Problem']})
        check(fixture('fault-fatal-trap'), {'main': []})

        # Unknown dispatch must propagate to callers without erasing known
        # faults. The ordinary callback itself has a complete empty summary.
        check(write('indirect', INDIRECT), {
            'price': [], 'caller': ['Known'], 'main': ['Known'],
        }, incomplete=('caller', 'main'))

        # An always-raising cleanup call prevents resuming the saved fault.
        replaced = write('cleanup-call', PROPAGATION.replace('fn main() -> i32', """fn stop_now() -> void
    raise Other { code: 10 }
end fn
fn overridden() -> i32
    attempt
        raise Problem { code: 11 }
    recover
        stop_now()
    end attempt
    return 0
end fn
fn main() -> i32"""))
        check(replaced, {'stop_now': ['Other'], 'overridden': ['Other']})
        targeted = write('target', """struct Problem
    code: i32
end struct
fn main() -> i32
@if cfg(platform = "ios")
    raise Problem { code: 12 }
@endif
    return 0
end fn
""")
        for target, types in [('ios/arm64', ['Problem']), ('linux/x86_64', [])]:
            answer = invoke(targeted, '--cfg-target=' + target)
            assert answer.returncode == 0, answer.stderr
            row = next(r for r in json.loads(answer.stdout)['functions'] if r['name'] == 'main')
            assert row['escapes'] == types and row['complete'], row
            checks += 1

        assert all(path.suffix == '.ny' for path in work.iterdir()), list(work.iterdir())
        previous = work / 'previous.nil'
        previous.write_bytes(b'keep previous build')
        for flags in (('--faults',), ('--no-typecheck',), ('--native',), ('-o', previous)):
            result = invoke(program, *flags)
            assert result.returncode > 0 and b'--faults' in result.stderr, (flags, result)
            assert not result.stdout and previous.read_bytes() == b'keep previous build', result
            checks += 1
        bad = write('invalid', 'fn main() -> i32\n    raise 1\n    return 0\nend fn\n')
        result = invoke(bad)
        assert result.returncode > 0 and b'concrete struct' in result.stderr, result
        assert not result.stdout, result
        checks += 1

    print(f'{checks} fault report checks passed')


if __name__ == '__main__':
    main()
