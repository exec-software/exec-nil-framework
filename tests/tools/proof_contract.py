#!/usr/bin/env python3
"""Check both property grammars, proof failures and execution after erasure."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


REPO = Path(__file__).resolve().parents[2]
EXPECTED = """Seats after booking 3 of 8
5
Seats after requesting 9 of 8
8
Can a group book the last 8 seats?
yes
"""


def check_demo_index(report, source):
    reflection = report['reflection']
    names = {d['id']: d['name'] for d in reflection['declarations'] if d['kind'] == 'function'}
    text = source.read_bytes()
    lines = text.splitlines(keepends=True)
    claims = [(n, line) for n, line in enumerate(lines, 1)
              if line.lstrip().startswith((b'assert property(', b'giving '))]
    assert len(claims) == len(reflection['properties']) == 5
    index = report['semantic']
    symbols = {s['start']: s for s in index['symbols']}
    references = {r['start']: r['symbol_id'] for r in index['references']}
    parameters = {name: symbols[text.index(name)]['id'] for name in (b'available', b'requested')}
    result_ids = set()
    for i, ((number, line), claim) in enumerate(zip(claims, reflection['properties'])):
        assert names[claim['owner_id']] == ('seats_after' if i < 4 else 'can_reserve'), claim
        assert claim['line'] == number and claim['verified'] is True, claim
        assert claim['conditional'] == (i in (1, 2, 3)), claim
        # Each clause introduces a fresh result, including repeated spellings.
        start = sum(map(len, lines[:number - 1]))
        name = b'balance' if i < 4 else b'accepted'
        symbol = symbols[start + line.index(name)]
        assert symbol['name'] == name.decode() and symbol['id'] not in result_ids, symbol
        result_ids.add(symbol['id'])
        assert references[start + line.rindex(name)] == symbol['id'], (symbol, references)
        if claim['conditional']:
            guard = line.index(b' when ' if source.suffix == '.ny' else b' provided ')
            for name, param_id in parameters.items():
                if name in line[guard:]:
                    assert references[start + line.index(name, guard)] == param_id, (line, references)


def program(language, clause, body, parameter=None, main=None):
    """Keep the checked function unused unless a test specifically calls it."""
    if language == 'ny':
        return (f'fn probe({parameter or "x: i64"}) -> i64\n{clause}\n{body}\nend fn\n'
                f'fn main() -> i32\n{main or ""}\nreturn 0\nend fn\n')
    return ('book tests.proofs\n'
            f'probe receives {parameter or "x as number"} returns number\n'
            f'{clause}\nbegin paragraph\n{body}\nend paragraph\n'
            f'main returns override integer begin paragraph\n{main or ""}\ngive 0\nend paragraph\n')


def failures(language):
    ny = language == 'ny'
    same = 'assert property(answer, answer == x)' if ny else 'giving answer always answer equals x'
    identity = 'return x' if ny else 'give x'

    def claim(predicate, guard=None, binder='answer'):
        if ny:
            condition = '' if guard is None else ' when ' + guard
            return f'assert property({binder}, {predicate}{condition})'
        condition = '' if guard is None else ' provided ' + guard
        return f'giving {binder} always {predicate}{condition}'

    # The first property is true. A later one fails at exactly one i64 input.
    bad = claim('answer > x' if ny else 'answer is greater than x',
                'x == 9223372036854775807' if ny else 'x equals 9223372036854775807')
    yield 'second-clause', program(language, same + '\n' + bad, identity), 'counterexample x=9223372036854775807'

    # These mathematical equalities hold. Their machine evaluations overflow.
    for name, expr in (
        ('add', 'x + 1' if ny else 'x plus 1'),
        ('subtract', 'x - 1' if ny else 'x minus 1'),
        ('multiply', 'x * 2' if ny else 'x times 2'),
        ('negate', '-x' if ny else 'minus x'),
        ('intermediate', '(x + 1) - 1' if ny else '(x plus 1) minus 1'),
        ('narrow', '2147483647 + 1' if ny else '2147483647 plus 1'),
    ):
        predicate = ('answer == ' if ny else 'answer equals ') + expr
        body = ('return ' if ny else 'give ') + expr
        yield name, program(language, claim(predicate), body), 'counterexample'

    condition = ('if x + 1 > x then return x end if' if ny else
                 'when x plus 1 is greater than x then give x end when')
    for name, statement, marker in (
        ('overflow-in-condition', condition, 'counterexample'),
        ('narrow-local', 'let tmp: i32 = x' if ny else 'value tmp as override integer is x', 'counterexample'),
        ('local-shadow', 'let x = 1' if ny else 'value x is 1', 'shadowing'),
        ('mutable-local', 'let mut tmp = x' if ny else 'variable tmp is x', 'immutable'),
        ('side-effect', 'println(x)' if ny else 'say x', 'unsupported statement'),
    ):
        yield name, program(language, same, statement + '\n' + identity), marker

    truth = 'true' if ny else 'yes'
    for label, op in (('quotient', '/' if ny else 'over'), ('remainder', '%' if ny else 'remainder')):
        for case, divisor in (('zero', '0'), ('overflow', '(-1)' if ny else '(minus 1)')):
            body = ('return ' if ny else 'give ') + f'x {op} {divisor}'
            yield label + '-' + case, program(language, claim(truth), body), 'counterexample'
    zero = '1 / x == 0' if ny else '1 over x equals 0'
    yield 'undefined-predicate', program(language, claim(zero), identity), 'division by zero'
    yield 'undefined-guard', program(language, claim(truth, zero), identity), 'division by zero'
    for name, clause, marker in (
        ('unsatisfiable', claim(truth, 'x < x' if ny else 'x is less than x'), 'unsatisfiable guard'),
        ('missing-guard', claim(truth, ''), None),
        ('numeric-guard', claim(truth, 'x'), 'boolean'),
        ('result-in-guard', claim(truth, 'answer == 0' if ny else 'answer equals 0'), 'answer'),
        ('numeric-predicate', claim('answer'), 'boolean'),
        ('unknown-name', claim('missing'), 'missing'),
        ('parameter-shadow', claim(truth, binder='x' if ny else 'X'), 'conflicts with a parameter'),
    ):
        yield name, program(language, clause, identity), marker
    parameter = 'ref x: i64' if ny else 'reference x as number'
    yield 'reference', program(language, same, identity, parameter), 'by-value'
    partial = ('if x > 0 then return x end if' if ny else
               'when x is greater than 0 then give x end when')
    yield 'fallthrough', program(language, same, partial), 'counterexample'


def step(language):
    # The property x + 1 uses mathematical addition even at INT32_MAX.
    # The executable expression must only be evaluated on the safe path.
    if language == 'ny':
        return '''fn step(x: i32, enabled: bool) -> i32
    assert property(answer, answer >= x and answer <= x + 1)
    assert property(answer, answer == x + 1 when enabled and x < 2147483647)
    if not enabled or x == 2147483647 or x + 1 <= x then
        return x
    end if
    return x + 1
end fn
fn main() -> i32
    println(step(41, true))
    println(step(41, false))
    println(step(2147483647, true))
    return 0
end fn
'''
    return '''book tests.counter
step receives x as override integer, enabled as boolean returns override integer
    giving answer always answer is at least x and answer is at most x plus 1
    giving answer always answer equals x plus 1 provided enabled and x is less than 2147483647
begin paragraph
    when not enabled or x equals 2147483647 or x plus 1 is at most x then
        give x
    end when
    give x plus 1
end paragraph
main returns override integer begin paragraph
    say step with x being 41, enabled being yes
    say step with x being 41, enabled being no
    say step with x being 2147483647, enabled being yes
    give 0
end paragraph
'''


def division(language):
    if language == 'ny':
        return program(language, '''assert property(r, r == x % 3)
assert property(r, r == x - (x / 3) * 3)
assert property(r, r == -1 when x == -7)
assert property(r, r == 1 when x == 7)
assert property(r, r == 1 / x when x == 1 or x == -1)''',
                       'return x % 3', main='println(probe(-7))\nprintln(probe(7))')
    return program(language, '''giving r always r equals x remainder 3
giving r always r equals x minus (x over 3) times 3
giving r always r equals minus 1 provided x equals minus 7
giving r always r equals 1 provided x equals 7
giving r always r equals 1 over x provided x equals 1 or x equals minus 1''',
                   'give x remainder 3', main='say probe with (minus 7)\nsay probe with 7')


def guarded(language):
    # Neither the guard nor the predicate adds a runtime check. The second
    # call is outside the claimed domain and must retain ordinary i64 wrapping.
    if language == 'ny':
        return program(language, 'assert property(answer, answer == x + 1 when x < 9223372036854775807)',
                       'return x + 1', main='println(probe(41))\nprintln(probe(9223372036854775807))')
    return program(language,
                   'giving Answer always ANSWER equals x plus 1 provided x is less than 9223372036854775807',
                   'give x plus 1', main='say probe with 41\nsay probe with 9223372036854775807')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--native', action='store_true', help='include LLVM JIT and native compilation')
    parser.add_argument('--unavailable', action='store_true', help='check a compiler without a proof solver')
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    checks = 0

    with tempfile.TemporaryDirectory(prefix='nil-properties-') as directory:
        root = Path(directory).resolve()

        def run(command, expected=0):
            result = subprocess.run(command, env=env, cwd=root, stdin=subprocess.DEVNULL,
                                    text=True, capture_output=True, timeout=120)
            assert result.returncode == expected, (command, result.returncode, result.stdout, result.stderr)
            return result

        def routes(source, output):
            nonlocal checks
            analyzed = run([compiler, '--no-stdlib', '--analyze', '--semantic-index', source])
            report = json.loads(analyzed.stdout)
            assert report['success'], analyzed
            if source.stem == 'ordinary':
                assert 'properties' not in report['reflection'], report['reflection']
            elif source.stem == 'reservations':
                check_demo_index(report, source)
            expected = root / 'expected.stdout'
            expected.write_text(output, encoding='utf-8', newline='\n')
            selection = 'all' if args.native else 'text-interpreter,binary-interpreter,bundle-text,bundle-binary'
            run([sys.executable, REPO / 'tests/routes/ny_route_matrix.py',
                 '--compiler', compiler, '--interpreter', interpreter, '--source', source,
                 '--expected-stdout', expected, '--expected-exit', '0', '--strict',
                 '--work-dir', root / 'runs', '--routes', selection, '--timeout', '30'])
            checks += 1 + (6 if args.native else 4)

        def reject(source, marker, all_routes=False, provider=None):
            nonlocal checks
            base = [compiler, '--no-stdlib']
            if provider:
                base.extend(['-I', provider.parent])
            analyzed = run([*base, '--analyze', source], 1)
            report = json.loads(analyzed.stdout)
            errors = [d for d in report['diagnostics'] if d['severity'] == 'error']
            assert not report['success'] and errors, (source, report)
            properties = report['reflection'].get('properties', [])
            assert all(p['verified'] is False for p in properties), (source, properties)
            if marker and marker.startswith(('counterexample', 'unavailable')):
                assert properties, (source, report['reflection'])
            if marker:
                matching = [d for d in errors if marker in d['message'].lower()
                            and d['path'] and d['start'] is not None]
                assert matching, (source, errors)
                if provider:
                    # Editor diagnostics belong to the property in the other
                    # language, even when the caller has its own line 3.
                    start = sum(len(s) for s in provider.read_bytes().splitlines(keepends=True)[:2])
                    assert any(Path(d['path']) == provider and d['start'] == start
                               for d in matching), (provider, errors)
            checks += 1
            modes = [('--no-bundle',), ('--no-bundle', '--emit-binary-nil', '--no-typecheck')]
            if all_routes:
                modes += [(), ('--emit-binary-nil',)]
                if args.native:
                    modes += [('--native',), ('--native', '--jit')]
            for index, flags in enumerate(modes):
                destination = root / 'out'
                destination.mkdir(exist_ok=True)
                # Check both fresh destinations and preservation of existing output.
                target = destination / ('app.exe' if os.name == 'nt' else 'app')
                before = {target: b'previous artifact'} if index % 2 else {}
                if before:
                    target.write_bytes(before[target])
                result = run([*base, '--quiet', *flags, '-o', target, source], 1)
                assert result.stderr and (not marker or marker in result.stderr.lower()), (source, result)
                assert {p: p.read_bytes() for p in destination.iterdir()} == before, (source, flags)
                if before:
                    target.unlink()
                checks += 1

        # Keep ordinary assertions available even when the solver is absent.
        ordinary = root / 'ordinary.ny'
        ordinary.write_text('fn main() -> i32\nassert.equal(6 * 7, 42)\nprintln(42)\nreturn 0\nend fn\n')
        routes(ordinary, '42\n')
        for language in ('ny', 'matrix'):
            demo = REPO / f'examples/proofs/reservations.{language}'
            if args.unavailable:
                reject(demo, 'unavailable', all_routes=True)
                continue
            routes(demo, EXPECTED)
            safe = root / f'guarded.{language}'
            safe.write_text(guarded(language), encoding='utf-8', newline='\n')
            routes(safe, '42\n-9223372036854775808\n')
            short = root / f'step.{language}'
            short.write_text(step(language), encoding='utf-8', newline='\n')
            routes(short, '42\n41\n2147483647\n')
            divided = root / f'division.{language}'
            divided.write_text(division(language), encoding='utf-8', newline='\n')
            routes(divided, '-1\n1\n')
            for name, source, marker in failures(language):
                path = root / f'{name}.{language}'
                path.write_text(source, encoding='utf-8', newline='\n')
                reject(path, marker, all_routes=name == 'second-clause')

        if not args.unavailable:
            # Recheck the actual replacement against the public service contract.
            # A post-check substitution would silently accept the false identity.
            service = root / 'identity.ny'
            service.write_text("""@service("sample.identity")
fn identity(x: i64) -> i64
    assert property(answer, answer == x)
    return x
end fn
@test_provider("sample.identity")
fn constant_value(x: i64) -> i64
    return 0
end fn
@test
fn example_test() -> void
    println(identity(1))
end fn
""", encoding='utf-8')
            for mode in (['--test-list'], ['--test', '--no-bundle', '-o', root / 'service.nil']):
                run([compiler, '--no-stdlib', *mode, service])
                bad = run([compiler, '--no-stdlib', *mode, '--test-provider', 'sample.identity', service], 1)
                assert 'counterexample' in bad.stderr and 'identity' in bad.stderr, bad
                checks += 2

            for language in ('ny', 'matrix'):
                folder = root / ('import-from-' + language)
                folder.mkdir()
                provider = folder / ('helper.' + language)
                if language == 'ny':
                    source = ('module helper\npub fn probe(x: i64) -> i64\n'
                              'assert property(answer, answer > x)\nreturn x\nend fn\n')
                    caller = folder / 'caller.matrix'
                    consumer = ('book caller\nread helper\nmain returns override integer begin paragraph\n'
                                'say helper::probe with 1\ngive 0\nend paragraph\n')
                else:
                    source = ('book helper\npublic probe receives x as number returns number\n'
                              'giving answer always answer is greater than x\nbegin paragraph\ngive x\nend paragraph\n')
                    caller = folder / 'caller.ny'
                    consumer = 'import helper\nfn main() -> i32\nprintln(helper::probe(1))\nreturn 0\nend fn\n'
                provider.write_text(source, encoding='utf-8', newline='\n')
                caller.write_text(consumer, encoding='utf-8', newline='\n')
                reject(caller, 'counterexample', provider=provider)
    print(f'{checks} property, analyzer, artifact and execution checks passed')


if __name__ == '__main__':
    main()
