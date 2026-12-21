#!/usr/bin/env python3
"""Check caller obligations, including proof failures before artifact emission."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


REPO = Path(__file__).resolve().parents[2]
LIMIT = 9223372036854775807
EXPECTED = """Payload bytes in a 1500-byte packet
1480
Packet shorter than its header
0
Negative header length
0
"""


def check_index(report, source):
    reflection = report['reflection']
    owners = {d['name']: d['id'] for d in reflection['declarations'] if d['kind'] == 'function'}
    conditions = reflection['preconditions']
    assert len(conditions) == 2 and len(reflection['properties']) == 4, reflection
    assert all(p['verified'] for p in reflection['properties'])
    text = source.read_bytes()
    lines = text.splitlines(keepends=True)
    # Both functions use the same names. Each requirement must resolve to
    # the helper's parameter, even when a call writes its labels in reverse.
    symbols = {s['start']: s['id'] for s in report['semantic']['symbols']}
    uses = {r['start']: r['symbol_id'] for r in report['semantic']['references']}
    requirements = [n for n, line in enumerate(lines) if line.lstrip().startswith((b'where (', b'requires '))]
    assert len(requirements) == len(conditions)
    signature = text.index(b'packet', sum(map(len, lines[:requirements[0] - 1])))
    for n, condition in zip(requirements, conditions):
        assert condition == {'owner_id': owners['subtract_header'], 'line': n + 1, 'verified': True}, condition
        start = sum(map(len, lines[:n]))
        for name in (b'header', b'packet'):
            if name in lines[n]:
                assert uses[start + lines[n].index(name)] == symbols[text.index(name, signature)], condition


def fixtures(language):
    """The helper has only a precondition. Its body must still be checked."""
    ny = language == 'ny'
    requirement = f'where (x < {LIMIT})' if ny else f'requires x is less than {LIMIT}'
    increment = 'x + 1' if ny else 'x plus 1'
    call = 'advance(x)' if ny else 'advance with x'
    identity = 'assert property(r, r == x)' if ny else 'giving r always r equals x'

    def function(name, clauses, expression, prefix=''):
        if ny:
            return f'fn {name}(x: i64) -> i64\n{clauses}\n{prefix}return {expression}\nend fn\n'
        return (f'{name} receives x as number returns number\n{clauses}\nbegin paragraph\n'
                f'{prefix}give {expression}\nend paragraph\n')

    def program(functions, main=''):
        if ny:
            return functions + f'fn main() -> i32\n{main}\nreturn 0\nend fn\n'
        return ('book tests.calls\n' + functions +
                f'main returns override integer begin paragraph\n{main}\ngive 0\nend paragraph\n')

    helper = function('advance', requirement, increment)
    advance = 'println(advance(41))' if ny else 'say advance with 41'
    yield 'literal', program(helper, advance), None, '42\n'

    # Prove two distinct calls, including a precondition on the first result.
    # Widen the branch by one and exactly one input violates the second call.
    if ny:
        nested = 'advance(advance(x))'
        branch = f'if x >= {LIMIT - 1} then return x end if\n'
        larger = 'assert property(r, r >= x)'
        main = f'println(pair(40))\nprintln(pair({LIMIT - 1}))'
        guarded = f'assert property(r, r == x + 1 when x < {LIMIT})'
    else:
        nested = 'advance with (advance with x)'
        branch = f'when x is at least {LIMIT - 1} then give x end when\n'
        larger = 'giving r always r is at least x'
        main = f'say pair with 40\nsay pair with {LIMIT - 1}'
        guarded = f'giving r always r equals x plus 1 provided x is less than {LIMIT}'
    pair = function('pair', larger, nested, branch)
    yield 'nested', program(helper + pair, main), None, f'42\n{LIMIT - 1}\n'
    wrong = pair.replace(str(LIMIT - 1), str(LIMIT))
    yield 'nested-boundary', program(helper + wrong), f'counterexample.*x={LIMIT - 1}', None
    # A guarded guarantee cannot excuse an invalid call outside the guard.
    conditional = function('relay', guarded, call)
    yield 'guard-only', program(helper + conditional), f'counterexample.*x={LIMIT}', None
    yield 'wrong-result', program(helper + function('relay', requirement + '\n' + identity, call)), 'counterexample', None
    yield 'bad-literal', program(helper, advance.replace('41', str(LIMIT))), 'precondition', None
    local = 'let indirect = advance' if ny else 'value indirect is the paragraph advance'
    yield 'indirect', program(helper, local), 'precondition|direct call', None
    text_call = ('let indirect = "advance"\nprintln(indirect(1))' if ny else
                 'value indirect is "advance"\nsay indirect with 1')
    yield 'text-dispatch', program(helper, text_call), 'precondition|function type', None
    yield 'duplicate', program(helper + helper), 'duplicate|already declared|conflicts with', None
    literal_math = '2147483647 + 1' if ny else '2147483647 plus 1'
    yield 'overflow-in-argument', program(helper, advance.replace('41', '(' + literal_math + ')')), 'overflow', None
    if ny:
        yield 'implicit-hook', program(helper.replace('advance', 'panic'), 'assert.true(false)'), 'runtime hook', None
        indirect = 'let value: any = "advance"\nlet callback: fn(i64) -> i64 = value\nprintln(callback(1))'
        yield 'erased-callback', program(helper, indirect), 'precondition', None
        wrapper = 'fn erased(x: any) -> fn(i64) -> i64\nreturn x\nend fn\n'
        main = 'let callback = erased("advance")\nprintln(callback(1))'
        yield 'erased-return', program(helper + wrapper, main), 'precondition', None
        shadow = 'let sample__identity = "sample__advance"\nprintln(identity(0))'
        plain = function('identity', '', 'x')
        yield 'mangled-shadow', program('module sample\n' + helper + plain, shadow), None, '0\n'
    unchecked = function('relay', '', call)
    yield 'unchecked', program(helper + unchecked), 'precondition|checked caller', None
    conflicting = f'where (x == {LIMIT})' if ny else f'requires x equals {LIMIT}'
    invalid = [
        ('empty', 'where ()' if ny else 'requires', None),
        ('numeric', 'where (x)' if ny else 'requires x', 'boolean'),
        ('impossible', requirement + '\n' + conflicting, 'unsatisfiable'),
        ('undefined', 'where (1 / x == 0)' if ny else 'requires 1 over x equals 0', 'division by zero'),
        ('misplaced', identity + '\n' + requirement, None),
    ]
    for name, clauses, error in invalid:
        yield name, program(function('advance', clauses, 'x')), error, None
    overflow = function('advance', requirement, increment.replace('1', '2'))
    yield 'overflow', program(overflow), f'counterexample.*x={LIMIT - 1}', None
    self_call = function('advance', requirement, call)
    yield 'recursive', program(self_call), 'recurs|cycl', None
    mutual = function('advance', requirement, call.replace('advance', 'relay')) + function('relay', requirement, call)
    yield 'mutual', program(mutual), 'recurs|cycl', None


def ordered_conditions(language):
    """Only evaluate the second requirement for inputs satisfying the first."""
    if language == 'ny':
        first, second = 'where (x > 0)', 'where (1 / x == 0)'
        program = f'''fn enough(x: i64) -> bool
{first}
{second}
return true
end fn
fn eligible(x: i64) -> bool
assert property(ok, ok == (x > 1))
return x > 1 and enough(x)
end fn
fn main() -> i32
if eligible(0) or eligible(1) or not eligible(2) then return 1 end if
println(2)
return 0
end fn
'''
        guard, weaker = 'x > 1 and', 'x > 0 and'
    else:
        first, second = 'requires x is greater than 0', 'requires 1 over x equals 0'
        program = f'''book tests.shortcircuit
enough receives x as number returns boolean
{first}
{second}
begin paragraph
give yes
end paragraph
eligible receives x as number returns boolean
giving ok always ok equals (x is greater than 1)
begin paragraph
give x is greater than 1 and (enough with x)
end paragraph
main returns override integer begin paragraph
when (eligible with 0) or (eligible with 1) or not (eligible with 2) then give 1 end when
say 2
give 0
end paragraph
'''
        guard, weaker = 'x is greater than 1 and', 'x is greater than 0 and'
    yield 'ordered', program, None, '2\n'
    yield 'reversed', program.replace(first + '\n' + second, second + '\n' + first), 'division by zero', None
    yield 'short-circuit', program.replace(guard, weaker), 'counterexample.*x=1', None


# The caller is always in the other language. The lower bound is the
# helper's explicit requirement. The upper bound comes from its i32 ABI.
PROVIDERS = {
    'ny': '''module helper
pub fn bounded(x: i32) -> i32
where (x >= 0)
return x
end fn
''',
    'matrix': '''book helper
public bounded receives x as override integer returns override integer
requires x is at least 0
begin paragraph
give x
end paragraph
''',
}
CALLERS = {
    'ny': '''import helper
fn converted(x: i64) -> i64
assert property(r, r >= 0)
if x < 0 or x > 2147483647 then return 0 end if
return helper::bounded(x)
end fn
fn main() -> i32
println(converted(-1))
println(converted(2147483647))
println(converted(2147483648))
return 0
end fn
''',
    'matrix': '''book caller
read helper
converted receives x as number returns number
giving r always r is at least 0
begin paragraph
when x is less than 0 or x is greater than 2147483647 then give 0 end when
give helper::bounded with x
end paragraph
main returns override integer begin paragraph
say converted with (minus 1)
say converted with 2147483647
say converted with 2147483648
give 0
end paragraph
''',
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--native', action='store_true')
    parser.add_argument('--unavailable', action='store_true')
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    routes = 'all' if args.native else 'text-interpreter,binary-interpreter,bundle-text,bundle-binary'

    with tempfile.TemporaryDirectory(prefix='nil-callers-') as folder:
        work = Path(folder)
        out = work / 'out'
        out.mkdir()

        def run(command, code=0):
            result = subprocess.run(command, env=env, cwd=work, stdin=subprocess.DEVNULL,
                                    text=True, capture_output=True, timeout=90)
            assert result.returncode == code, (command, result.returncode, result.stdout, result.stderr)
            return result

        def check(source, error, expected, library=None):
            base = [compiler, '--no-stdlib']
            extra = []
            if library:
                base.extend(['-I', library])
                extra = ['--compiler-arg=-I', '--compiler-arg=' + str(library)]
            analysis = run([*base, '--analyze', '--semantic-index', source], int(expected is None))
            report = json.loads(analysis.stdout)
            if expected is not None:
                assert report['success'], (source, report['diagnostics'])
                if source.stem == 'calls':
                    check_index(report, source)
                    # The requirement expressions are erased. The dispatch
                    # restriction survives in both ordinary NIL encodings.
                    for flags in ([], ['--emit-binary-nil']):
                        artifact = work / 'calls.nil'
                        run([*base, '--no-bundle', *flags, '-o', artifact, source])
                        assert b'@nil_direct_only' in artifact.read_bytes(), (source, flags)
                        artifact.unlink()
                else:
                    conditions = report['reflection']['preconditions']
                    assert len(conditions) == (2 if source.stem == 'ordered' else 1), (source, conditions)
                    assert all(c['verified'] is True for c in conditions), (source, conditions)
                oracle = work / 'output.txt'
                oracle.write_text(expected, encoding='utf-8', newline='\n')
                run([sys.executable, REPO / 'tests/routes/ny_route_matrix.py',
                     '--compiler', compiler, '--interpreter', interpreter, '--source', source,
                     '--expected-stdout', oracle, '--expected-exit', '0', '--strict',
                     '--work-dir', work / 'runs', '--routes', routes, '--timeout', '30', *extra])
                return

            errors = [d for d in report['diagnostics'] if d['severity'] == 'error']
            assert not report['success'] and errors, (source, report)
            if error:
                assert any(re.search(error, d['message'], re.I) and d['start'] is not None
                           and Path(d['path']) == source for d in errors), (source, errors)
            for kind in ('preconditions', 'properties'):
                assert all(c['verified'] is False for c in report['reflection'].get(kind, [])), (source, kind)
            # A failed compile may neither leave a new artifact nor replace a previous one.
            modes = [('--no-bundle',), ('--no-bundle', '--emit-binary-nil', '--no-typecheck')]
            if source.stem == 'nested-boundary':
                modes.extend([(), ('--emit-binary-nil',)])
                if args.native:
                    modes.extend([('--native',), ('--native', '--jit')])
            for n, flags in enumerate(modes):
                target = out / ('attempt.exe' if os.name == 'nt' else 'attempt')
                before = {target: b'prior output'} if n % 2 else {}
                if before:
                    target.write_bytes(before[target])
                result = run([*base, '--quiet', *flags, '-o', target, source], 1)
                assert result.stderr and (not error or re.search(error, result.stderr, re.I)), (source, result)
                assert {p: p.read_bytes() for p in out.iterdir()} == before, (source, flags)
                if before:
                    target.unlink()

        for language in ('ny', 'matrix'):
            example = REPO / f'examples/proofs/calls.{language}'
            check(example, 'unavailable' if args.unavailable else None, None if args.unavailable else EXPECTED)
            for name, text, error, expected in (*fixtures(language), *ordered_conditions(language)):
                source = work / f'{name}.{language}'
                source.write_text(text, encoding='utf-8', newline='\n')
                if args.unavailable:
                    # The first fixture has no postcondition that could incidentally require a solver.
                    check(source, 'unavailable', None)
                    break
                check(source, error, expected)
            if args.unavailable:
                continue
            provider_language = 'matrix' if language == 'ny' else 'ny'
            folder = work / ('from-' + provider_language)
            folder.mkdir()
            provider = folder / ('helper.' + provider_language)
            provider.write_text(PROVIDERS[provider_language], encoding='utf-8', newline='\n')
            caller = work / ('imported.' + language)
            for form in ('source', 'binary'):
                if form == 'binary':
                    run([compiler, '--quiet', '--no-stdlib', '--no-bundle', '--emit-binary-nil',
                         '--emit-library', '-o', folder / 'helper.nil', provider])
                    provider.unlink()
                text = CALLERS[language]
                low = 'x < 0' if language == 'ny' else 'x is less than 0'
                relaxed = 'x < -1' if language == 'ny' else 'x is less than minus 1'
                for body, error, expected in (
                        (text, None, '0\n2147483647\n0\n'),
                        (text.replace(low, relaxed), 'counterexample.*x=-1', None),
                        (text.replace('2147483647', '2147483648', 1), 'counterexample.*x=2147483648', None)):
                    caller.write_text(body, encoding='utf-8', newline='\n')
                    check(caller, error, expected, folder)
        # The helper itself has a valid conditional guarantee. Its caller
        # reaches overflow outside the guard. The diagnostic must locate
        # the call in the caller's file and retain the inner source line.
        if not args.unavailable:
            provider = work / 'increment.ny'
            provider.write_text("""module increment
pub fn advance(x: i64) -> i64
    assert property(r, r == x + 1 when x < 9223372036854775807)
    # The failing operation has a different line from the caller.
    return x + 1
end fn
""", encoding='utf-8')
            relay = work / 'relay.ny'
            relay.write_text("""import increment
fn relay(x: i64) -> i64
    assert property(r, r > x)
    return increment::advance(x)
end fn
""", encoding='utf-8')
            report = json.loads(run([compiler, '--no-stdlib', '--analyze', '-I', work, relay], 1).stdout)
            error = report['diagnostics'][0]
            assert Path(error['path']) == relay and error['start'] is not None, error
            assert relay.read_bytes()[:error['start']].count(b'\n') == 3, error
            assert "inside 'advance' (line 5)" in error['message'] and f'x={LIMIT}' in error['message'], error
    print('Caller preconditions passed both languages, artifact checks and enabled execution routes.')


if __name__ == '__main__':
    main()
