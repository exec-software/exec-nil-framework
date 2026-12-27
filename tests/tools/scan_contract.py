#!/usr/bin/env python3
"""Prove scan invariants, check false claims and compare all enabled routes."""

import argparse
from itertools import product
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


REPO = Path(__file__).resolve().parents[2]
EXAMPLES = REPO / 'examples/proofs'
EXPECTED = """First negative index
2
No negative reading
3
Empty input
0
"""
BOUNDS = 'array index out of bounds'
LIMIT = (1 << 63) - 1


def replace(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def check_index(source, report):
    reflection = report['reflection']
    owner, = [d['id'] for d in reflection['declarations']
              if d['kind'] == 'function' and d['name'] == 'first_negative']
    lines = source.read_bytes().splitlines(keepends=True)
    loop, = [n for n, line in enumerate(lines, 1) if line.lstrip().startswith((b'while ', b'repeat while '))]
    clauses = [n for n, line in enumerate(lines, 1)
               if n > loop and line.lstrip().startswith((b'assert property(', b'always '))]
    assert len(clauses) == 2 and len(reflection['properties']) == 2
    assert reflection['invariants'] == [
        {'owner_id': owner, 'loop_line': loop, 'line': n, 'verified': True} for n in clauses
    ], reflection.get('invariants')
    # An invariant sees the incoming mutable index and the original array,
    # not a new variable or a result name from a postcondition.
    symbols = {s['name'].encode(): s['id'] for s in report['semantic']['symbols']
               if s['kind'] in ('parameter', 'variable')}
    references = {r['start']: r['symbol_id'] for r in report['semantic']['references']}
    for n in clauses:
        line = lines[n - 1]
        offset = sum(map(len, lines[:n - 1]))
        for name in (b'index', b'items'):
            if name in line:
                assert references[offset + line.index(name)] == symbols[name], (source, n, name)


def samples(language, example):
    """The property is a safety guarantee. Independently test that the first hit wins."""
    ny = language == 'ny'
    header = 'fn main() -> i32' if ny else 'main returns override integer begin paragraph'
    body = [example.partition(header)[0], header]
    inputs = [row for n in range(4) for row in product((-1, 0, 1), repeat=n)]
    inputs.extend([(LIMIT, -LIMIT - 1), (0,) * 256 + (-1,), (2,) * 257])
    expected = []
    for n, row in enumerate(inputs):
        name = f'sample{n}'
        numbers = [str(v) for v in row]
        if row:
            numbers[0] = '(' + numbers[0] + (') as i64' if ny else ') becomes number')
        literal = '[' + ', '.join(numbers) + ']'
        if ny:
            body.extend([f'    let {name}: array<i64> = {literal}', f'    println(first_negative({name}))'])
        else:
            body.extend([f'    value {name} as array of number is {literal}', f'    say first-negative with {name}'])
        expected.append(next((i for i, v in enumerate(row) if v < 0), len(row)))
    # Grow a real array and move a single hit through every position.
    # One final unmodified scan at each size must return the length.
    body.append('''    let mut readings: array<i64> = []
    let mut size: i64 = 0
    while size <= 128
        let mut hit: i64 = 0
        while hit < size
            readings[hit] = -1
            println(first_negative(readings))
            readings[hit] = hit
            hit = hit + 1
        end while
        println(first_negative(readings))
        readings.push(size)
        size = size + 1
    end while''' if ny else '''    variable readings as array of number is []
    variable capacity as number is 0
    repeat while capacity is at most 128
        variable hit as number is 0
        repeat while hit is less than capacity
            set readings at hit to minus 1
            say first-negative with readings
            set readings at hit to hit
            set hit to hit plus 1
        end repeat
        say first-negative with readings
        append capacity to readings
        set capacity to capacity plus 1
    end repeat''')
    for size in range(129):
        expected.extend(range(size + 1))
    body.append('    return 0\nend fn\n' if ny else '    give 0\nend paragraph\n')
    return '\n'.join(body), ''.join(f'{v}\n' for v in expected)


def violations(language, example):
    if language == 'ny':
        initial, bad = 'let mut index: i64 = 0', 'let mut index: i64 = 1'
        test, weak = 'while index < items.len()', 'while index <= items.len()'
        step = 'index = index + 1'
        access, past = 'items[index]', 'items[index + 1]'
        exit_line, wrong = 'end while\n    return index', 'end while\n    return index + 1'
        result_guard = 'found == items.len() or '
        invariant, numeric = 'assert property(index >= 0)', 'assert property(index)'
        claims = '    assert property('
        facts = '        assert property('
    else:
        initial, bad = 'variable index as number is 0', 'variable index as number is 1'
        test, weak = 'repeat while index is less than', 'repeat while index is at most'
        step = 'set index to index plus 1'
        access, past = 'items at index', 'items at (index plus 1)'
        exit_line, wrong = 'end repeat\n    give index', 'end repeat\n    give index plus 1'
        result_guard = 'found equals (the length of items) or '
        invariant, numeric = 'always index is at least 0', 'always index'
        claims, facts = '    giving ', '        always '
    yield 'entry', replace(example, initial, bad), 'invariant.*entry|entry.*invariant'
    # A step of two can also overflow at the signed limit. Strengthening
    # the entry fact instead isolates preservation from arithmetic hazards.
    unchanged = 'assert property(index == 0)' if language == 'ny' else 'always index equals 0'
    yield 'preservation', replace(example, invariant, unchanged), 'preserv'
    yield 'stationary', replace(example, step, step[:-1] + '0'), 'progress'
    yield 'past-end', replace(example, test, weak), BOUNDS
    yield 'shifted-access', replace(example, access, past), BOUNDS
    yield 'wrong-exit', replace(example, exit_line, wrong), 'counterexample'
    yield 'unsafe-result', replace(example, result_guard, ''), BOUNDS
    yield 'numeric-invariant', replace(example, invariant, numeric), 'boolean'
    for label, prefix in [('missing', facts), ('unowned', claims)]:
        yield label, ''.join(line for line in example.splitlines(keepends=True)
                             if not line.startswith(prefix)), 'invariant'


def guarded_access(language):
    if language == 'ny':
        source = '''fn read_or_zero(items: array<i64>, offset: i64) -> i64
    assert property(r, r == items[offset] when offset >= 0 and offset < items.len())
    assert property(r, r == 0 when offset < 0 or offset >= items.len())
    if offset < 0 or offset >= items.len() then return 0 end if
    return items[offset]
end fn

fn main() -> i32
    let items: array<i64> = [23 as i64, -5]
    println(read_or_zero(items, -1))
    println(read_or_zero(items, 0))
    println(read_or_zero(items, 1))
    println(read_or_zero(items, 2))
    return 0
end fn
'''
        lower, upper = 'if offset < 0 or ', 'offset >= items.len() then'
        no_lower, no_upper = 'if ', 'offset > items.len() then'
        guard, unsafe = 'when offset >= 0 and offset < items.len()', 'when items[offset] == 0'
    else:
        source = '''book tests.guarded
read-or-zero receives items as array of number, offset as number returns number
    giving r always r equals (items at offset) provided offset is at least 0 and offset is less than (the length of items)
    giving r always r equals 0 provided offset is less than 0 or offset is at least (the length of items)
begin paragraph
    when offset is less than 0 or offset is at least (the length of items) then give 0 end when
    give items at offset
end paragraph

main returns override integer begin paragraph
    value items as array of number is [23, -5]
    say read-or-zero with items being items, offset being (minus 1)
    say read-or-zero with items being items, offset being 0
    say read-or-zero with items being items, offset being 1
    say read-or-zero with items being items, offset being 2
    give 0
end paragraph
'''
        lower, upper = 'when offset is less than 0 or ', 'offset is at least (the length of items) then'
        no_lower, no_upper = 'when ', 'offset is greater than (the length of items) then'
        guard = 'provided offset is at least 0 and offset is less than (the length of items)'
        unsafe = 'provided (items at offset) equals 0'
    return source, [
        ('negative-index', replace(source, lower, no_lower), BOUNDS),
        ('at-length', replace(source, upper, no_upper), BOUNDS),
        ('unsafe-guard', replace(source, guard, unsafe), BOUNDS),
    ]


def forwarded_access(language):
    # The size and contents of the argument must survive a checked call.
    if language == 'ny':
        source = '''fn head(items: array<i64>) -> i64
    where (items.len() > 0)
    assert property(r, r == items[0])
    return items[0]
end fn

fn head_or_zero(readings: array<i64>) -> i64
    assert property(r, r == readings[0] when readings.len() > 0)
    assert property(r, r == 0 when readings.len() == 0)
    if readings.len() == 0 then return 0 end if
    return head(readings)
end fn

fn main() -> i32
    let readings: array<i64> = [8 as i64, 9]
    println(head_or_zero([]))
    println(head_or_zero(readings))
    println(head([9223372036854775807]))
    return 0
end fn
'''
        guard = '    if readings.len() == 0 then return 0 end if\n'
        condition, unsafe = 'where (items.len() > 0)', 'where (items[0] > 0)'
    else:
        source = '''book tests.forwarded
head receives items as array of number returns number
    requires (the length of items) is greater than 0
    giving r always r equals (items at 0)
begin paragraph
    give items at 0
end paragraph

head-or-zero receives readings as array of number returns number
    giving r always r equals (readings at 0) provided (the length of readings) is greater than 0
    giving r always r equals 0 provided (the length of readings) equals 0
begin paragraph
    when (the length of readings) equals 0 then give 0 end when
    give head with readings
end paragraph

main returns override integer begin paragraph
    value readings as array of number is [8, 9]
    say head-or-zero with []
    say head-or-zero with readings
    say head with [9223372036854775807]
    give 0
end paragraph
'''
        guard = '    when (the length of readings) equals 0 then give 0 end when\n'
        condition, unsafe = 'requires (the length of items) is greater than 0', 'requires (items at 0) is greater than 0'
    return source, [
        ('empty-literal', replace(source, '[9223372036854775807]', '[]'), 'precondition'),
        ('unproved-forward', replace(source, guard, ''), 'precondition'),
        ('unsafe-condition', replace(source, condition, unsafe), BOUNDS),
    ]


def backward_scan(language):
    # Proving count + remaining <= length requires both mutable variables
    # to survive the merge between the hit and miss paths.
    if language == 'ny':
        source = '''fn count_negative(items: array<i64>) -> i64
    assert property(n, n >= 0 and n <= items.len())
    let mut remaining: i64 = items.len()
    let mut count: i64 = 0
    while remaining > 0
        assert property(remaining >= 0)
        assert property(count >= 0)
        assert property(count + remaining <= items.len())
        remaining = remaining - 1
        if items[remaining] < 0 then
            count = count + 1
        end if
    end while
    return count
end fn

fn main() -> i32
    let items: array<i64> = [9 as i64, -1, 0, -2, -3]
    println(count_negative(items))
    println(count_negative([]))
    return 0
end fn
'''
        step = 'remaining = remaining - 1'
        update = 'count = count + 1'
    else:
        source = '''book tests.backward
count-negative receives items as array of number returns number
    giving n always n is at least 0 and n is at most (the length of items)
begin paragraph
    variable remaining as number is the length of items
    variable count as number is 0
    repeat while remaining is greater than 0
        always remaining is at least 0
        always count is at least 0
        always count plus remaining is at most (the length of items)
        set remaining to remaining minus 1
        when (items at remaining) is less than 0 then
            set count to count plus 1
        end when
    end repeat
    give count
end paragraph

main returns override integer begin paragraph
    value items as array of number is [9, -1, 0, -2, -3]
    say count-negative with items
    say count-negative with []
    give 0
end paragraph
'''
        step = 'set remaining to remaining minus 1'
        update = 'set count to count plus 1'
    # Moving the decrement into the hit branch leaves the miss path
    # stationary. Index the last remaining element before decrementing.
    access = 'items[remaining]' if language == 'ny' else 'items at remaining'
    last = 'items[remaining - 1]' if language == 'ny' else 'items at (remaining minus 1)'
    stationary = replace(replace(source, access, last), '        ' + step + '\n', '')
    stationary = replace(stationary, update, update + '\n            ' + step)
    return source, [
        ('branch-progress', stationary, 'progress'),
        ('bad-accumulator', replace(source, update, update[:-1] + '2'), 'preserv|overflow'),
    ]


def narrow_scan(language):
    # LEN is a signed 64-bit word. An i32 counter requires a separate bound,
    # even though no real test needs a multi-gigabyte allocation.
    if language == 'ny':
        bound = '    where (items.len() <= 2147483647)\n'
        source = '''fn size_of(items: array<i64>) -> i64
    where (items.len() <= 2147483647)
    assert property(n, n == items.len())
    let mut index: i32 = 0
    while index < items.len()
        assert property(index >= 0 and index <= items.len())
        index = index + 1
    end while
    return index
end fn

fn main() -> i32
    println(size_of([9223372036854775807]))
    return 0
end fn
'''
    else:
        bound = '    requires (the length of items) is at most 2147483647\n'
        source = '''book tests.narrow
size-of receives items as array of number returns number
    requires (the length of items) is at most 2147483647
    giving n always n equals (the length of items)
begin paragraph
    variable index as override integer is 0
    repeat while index is less than (the length of items)
        always index is at least 0 and index is at most (the length of items)
        set index to index plus 1
    end repeat
    give index
end paragraph

main returns override integer begin paragraph
    say size-of with [9223372036854775807]
    give 0
end paragraph
'''
    return source, [('unbounded-counter', replace(source, bound, ''), '(?:i32|override integer) overflow.*index=2147483647')]


def imported_scan(language):
    # A caller in the other language must reuse the same symbolic scan exit
    # for the bounds check and the read, even with only a binary import.
    if language == 'ny':
        return '''import helper
fn checked_read(items: array<i64>) -> i64
    assert property(r, r <= 0)
    let index: i64 = helper::first_negative(items)
    if index == items.len() then return 0 end if
    return items[index]
end fn
fn main() -> i32
    let items: array<i64> = [1 as i64, -7, -2]
    println(checked_read(items))
    println(checked_read([]))
    return 0
end fn
''', '    if index == items.len() then return 0 end if\n'
    return '''book caller
read helper
checked-read receives items as array of number returns number
    giving r always r is at most 0
begin paragraph
    value index as number is helper::first-negative with items
    when index equals (the length of items) then give 0 end when
    give items at index
end paragraph
main returns override integer begin paragraph
    value readings as array of number is [1, -7, -2]
    say checked-read with readings
    say checked-read with []
    give 0
end paragraph
''', '    when index equals (the length of items) then give 0 end when\n'


def ny_call_violations(example):
    # A proof inside a later argument must not forget an earlier overflow
    # or try to report outer parameter values before they have been bound.
    yield 'nested-overflow', '''fn count(n: i64) -> i64
    where (n >= 0)
    assert property(r, r == n)
    let mut i: i64 = 0
    while i < n
        assert property(i >= 0 and i <= n)
        i = i + 1
    end while
    return i
end fn

fn pair(a: i64, b: i64) -> i64
    where (a > 0)
    return b
end fn

fn main() -> i32
    println(pair(2147483647 + 1, count(2)))
    return 0
end fn
''', 'i32 overflow'

    scan = example.partition('fn main()')[0]

    def program(body, signature=scan):
        return signature + 'fn main() -> i32\n' + body + '\n    return 0\nend fn\n'

    # The array model must remain valid through aliases and nested shapes.
    alias = 'type Readings = array<i64>\n' + replace(scan, 'items: array<i64>', 'items: Readings')
    yield 'aliased-any', program('''    let bad: any = "123"
    println(first_negative(bad))''', alias), 'array<i64>|array proof'
    yield 'nested-any', program('''    let bad: any = "123"
    let values: array<array<i64>> = [bad]
    println(first_negative(values[0]))'''), 'array<i64>|array proof'

    yield 'uninitialized-array', program('''    let values: array<i64>
    println(first_negative(values))'''), 'initial value'
    yield 'mixed-any', program('''    let bad: any = "123"
    let values: array<i64> = [0 as i64, bad]
    println(first_negative(values))'''), 'element type'

    # A legacy dynamic name cannot create a typed callback for a scan.
    function = '    let f: any = "first_negative"\n'
    yield 'indirect-any', program(function + '    println(f("123"))'), 'function type|callback'
    yield 'erased-target', program(function + '''    let g: fn(text) -> i64 = f
    println(g("123"))'''), 'function value|callback'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--native', action='store_true')
    parser.add_argument('--unavailable', action='store_true')
    args = parser.parse_args()
    compiler, interpreter = args.compiler.resolve(strict=True), args.interpreter.resolve(strict=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    routes = 'all' if args.native else 'text-interpreter,binary-interpreter,bundle-text,bundle-binary'

    with tempfile.TemporaryDirectory(prefix='nil-scan-') as folder:
        work = Path(folder)
        out = work / 'out'
        out.mkdir()

        def run(cmd, code=0):
            cp = subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, timeout=90,
                                text=True, capture_output=True)
            assert cp.returncode == code, (cmd, cp.returncode, cp.stdout[-1400:], cp.stderr[-1400:])
            return cp

        def check(source, *, output=None, error=None, library=None):
            base = [compiler, '--no-stdlib']
            extra = []
            if library:
                base.extend(['-I', library])
                extra = ['--compiler-arg=-I', '--compiler-arg=' + str(library)]
            analysis = run([*base, '--analyze', '--semantic-index', source], int(error is not None))
            report = json.loads(analysis.stdout)
            for kind in ('properties', 'invariants'):
                assert all(c['verified'] is (error is None) for c in report['reflection'].get(kind, [])), (source, kind)
            if error is None:
                assert report['success'] and report['reflection']['properties'], source
                if source.stem == 'scan':
                    check_index(source, report)
                if library:
                    assert len(report['reflection']['invariants']) == 2, source
                oracle = work / 'expected.stdout'
                oracle.write_text(output, encoding='utf-8', newline='\n')
                run([sys.executable, REPO / 'tests/routes/ny_route_matrix.py',
                     '--compiler', compiler, '--interpreter', interpreter, '--source', source,
                     '--expected-stdout', oracle, '--expected-exit', '0', '--strict',
                     '--work-dir', work / 'routes', '--routes', routes, '--timeout', '30', *extra])
                return
            errors = [d for d in report['diagnostics'] if d['severity'] == 'error']
            assert not report['success'] and any(
                re.search(error, d['message'], re.I) and d['start'] is not None and Path(d['path']) == source
                for d in errors), (source, errors)
            # Invalid proofs must leave prior output and the containing directory untouched.
            for flags in (['--no-bundle'], ['--no-typecheck', '--no-bundle', '--emit-binary-nil']):
                target = out / 'attempt.nil'
                before = {target: b'previous output'} if '--no-typecheck' in flags else {}
                if before:
                    target.write_bytes(before[target])
                cp = run([*base, '--quiet', *flags, '-o', target, source], 1)
                assert re.search(error, cp.stderr, re.I), (source, flags, cp.stderr)
                assert {p: p.read_bytes() for p in out.iterdir()} == before, (source, flags)
                if before:
                    target.unlink()

        for language in ('ny', 'matrix'):
            example = EXAMPLES / ('scan.' + language)
            guarded, failures = guarded_access(language)
            guarded_file = work / ('guarded.' + language)
            guarded_file.write_text(guarded, encoding='utf-8', newline='\n')
            if args.unavailable:
                check(example, error='unavailable')
                check(guarded_file, error='unavailable')
                continue
            check(example, output=EXPECTED)
            check(guarded_file, output='0\n23\n-5\n0\n')
            for name, fixture, expected in (('forwarded', forwarded_access, f'0\n8\n{LIMIT}\n'),
                                            ('backward', backward_scan, '3\n0\n'),
                                            ('narrow', narrow_scan, '1\n')):
                program, rejected = fixture(language)
                source = work / (name + '.' + language)
                source.write_text(program, encoding='utf-8', newline='\n')
                check(source, output=expected)
                failures.extend(rejected)
            text = example.read_text(encoding='utf-8')
            source = work / ('samples.' + language)
            sample_text, output = samples(language, text)
            source.write_text(sample_text, encoding='utf-8', newline='\n')
            check(source, output=output)
            if language == 'ny':
                failures.extend(ny_call_violations(text))
            for name, changed, error in (*violations(language, text), *failures):
                source = work / (name + '.' + language)
                source.write_text(changed, encoding='utf-8', newline='\n')
                check(source, error=error)

            other = 'matrix' if language == 'ny' else 'ny'
            library = work / ('from-' + other)
            library.mkdir()
            provider = library / ('helper.' + other)
            scan = (EXAMPLES / ('scan.' + other)).read_text(encoding='utf-8')
            if other == 'ny':
                scan = 'module helper\n' + scan.partition('fn main()')[0]
            else:
                scan = replace(scan.partition('main returns')[0], 'book examples.scan', 'book helper')
            provider.write_text(scan, encoding='utf-8', newline='\n')
            caller, guard = imported_scan(language)
            source = work / ('consumer.' + language)
            for form in ('source', 'binary'):
                if form == 'binary':
                    run([compiler, '--quiet', '--no-stdlib', '--no-bundle', '--emit-binary-nil',
                         '--emit-library', '-o', library / 'helper.nil', provider])
                    provider.unlink()
                source.write_text(caller, encoding='utf-8', newline='\n')
                check(source, output='-7\n0\n', library=library)
                source.write_text(replace(caller, guard, ''), encoding='utf-8', newline='\n')
                check(source, error=BOUNDS, library=library)
    print('Array bounds, loop invariants, artifact preservation and enabled scan routes passed.')


if __name__ == '__main__':
    main()
