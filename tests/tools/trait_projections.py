#!/usr/bin/env python3
"""Check projected aliases and record fields independently of caller generic names."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]

# Meter and Label choose different Item types. Blank deliberately has no
# implementation, even though it has the same fields as Meter.
TYPES = {
    'ny': """trait Cursor
    type Item
end trait
struct Meter
    raw: i64
end struct
impl Cursor for Meter
    type Item = i64
end impl
struct Label
    raw: text
end struct
impl Cursor for Label
    type Item = text
end impl
struct Blank
    raw: i64
end struct
""",
    'matrix': """book checks.projections
Cursor begin contract
    type Item
end contract
Meter begin record
    field raw as number
end record
Meter provides Cursor begin implementation
    type Item is number
end implementation
Label begin record
    field raw as text
end record
Label provides Cursor begin implementation
    type Item is text
end implementation
Blank begin record
    field raw as number
end record
""",
}

# Inside measure<Label>, the caller's T.Item is text. The T in the alias
# definition must instead bind to Meter and produce a numeric result.
ALIASES = {
    'ny': """type Output<T: Cursor> = T::Item
fn measure<T: Cursor>(sample: T::Item) -> Output<Meter>
    return 47
end fn
fn main() -> i32
    let label: Output<Label> = "west"
    let result: Output<Meter> = measure<Label>(label)
    println(label)
    println(result)
    return 0
end fn
""",
    'matrix': """Output of type T meeting Cursor means T.Item
measure of type T meeting Cursor receives sample as T.Item returns Output of Meter begin paragraph
    give 47
end paragraph
main returns override integer begin paragraph
    value caption as Output of Label is "west"
    value result as Output of Meter is measure of Label with caption
    say caption
    say result
    give 0
end paragraph
""",
}

# Exercise the concrete schema and the field loads separately. T is Label in
# the surrounding function but Meter in the record constructed inside it.
RECORDS = {
    'ny': """struct Batch<T: Cursor>
    first: T::Item
    samples: array<T::Item>
end struct
fn total<T: Cursor>(sample: T::Item) -> i64
    let row = Batch<Meter> { first: 41, samples: [6 as i64] }
    return row.first + row.samples[0]
end fn
fn main() -> i32
    let words = Batch<Label> { first: "west", samples: ["north", "east"] }
    println(words.first)
    println(words.samples[1])
    println(total<Label>(words.first))
    return 0
end fn
""",
    'matrix': """Batch of type T meeting Cursor begin record
    field first as T.Item
    field samples as array of T.Item
end record
total of type T meeting Cursor receives sample as T.Item returns number begin paragraph
    value row is build Batch of Meter with first being 41, samples being [6 becomes number]
    give row.first plus (row.samples at 0)
end paragraph
main returns override integer begin paragraph
    value words is build Batch of Label with first being "west", samples being ["north", "east"]
    say words.first
    say words.samples at 1
    say total of Label with words.first
    give 0
end paragraph
""",
}


def rejected_cases(language):
    ny = language == 'ny'
    alias = ALIASES[language]
    record = RECORDS[language]
    # Keep other alias uses out of this repro. The old checker accepted
    # Label's text as an Output<Meter> when both declarations used T.
    if ny:
        capture = alias.split('fn main')[0].replace('return 47', 'return sample')
        capture += 'fn main() -> i32\n    println(measure<Label>("west"))\n    return 0\nend fn\n'
    else:
        capture = alias.split('main returns')[0].replace('give 47', 'give sample')
        capture += ('main returns override integer begin paragraph\n'
                    '    say measure of Label with "west"\n    give 0\nend paragraph\n')
    yield 'alias-capture', capture, 'return type mismatch'
    result = 'Output<Meter>' if ny else 'Output of Meter'
    yield 'alias-incomplete', capture.replace(result, 'Output'), "type alias 'output' expects 1"
    if ny:
        yield 'alias-excess', capture.replace(result, 'Output<Meter, Label>'), "type alias 'output' expects 1"
    cases = (
        ('alias-unbound', alias, 'Output<T: Cursor>' if ny else 'Output of type T meeting Cursor',
         'Output<T>' if ny else 'Output of type T', 'unknown associated type'),
        ('alias-missing-impl', alias, 'Output<Label>' if ny else 'Output of Label',
         'Output<Blank>' if ny else 'Output of Blank', 'does not implement'),
        ('record-missing-impl', record, 'Batch<Meter>' if ny else 'Batch of Meter',
         'Batch<Blank>' if ny else 'Batch of Blank', 'does not implement'),
        ('record-wrong-item', record, '41', '"west"', 'type mismatch in struct field'),
        ('record-wrong-array', record, '[6 as i64]' if ny else '[6 becomes number]',
         '["west"]', 'type mismatch in struct field'),
    )
    for name, body, before, after, reason in cases:
        assert body.count(before) == 1, name
        yield name, body.replace(before, after), reason


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--native', action='store_true')
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    routes = 'all' if args.native else 'text-interpreter,binary-interpreter,bundle-text,bundle-binary'
    rejected = 0

    with tempfile.TemporaryDirectory(prefix='nil-trait-projections-') as temp:
        work = Path(temp).resolve()

        def run(*cmd, status=0):
            cp = subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                text=True, capture_output=True, timeout=120)
            if cp.returncode != status:
                raise AssertionError((cmd, cp.returncode, cp.stdout[:1800], cp.stderr[-1800:]))
            return cp

        for language, types in TYPES.items():
            for name, body, expected in (('alias', ALIASES[language], 'west\n47\n'),
                                         ('record', RECORDS[language], 'west\neast\n47\n')):
                source = work / f'{name}.{language}'
                source.write_text(types + body, encoding='utf-8', newline='\n')
                oracle = work / 'expected.stdout'
                oracle.write_text(expected, encoding='utf-8', newline='\n')
                run(sys.executable, ROOT / 'tests/routes/ny_route_matrix.py',
                    '--compiler', compiler, '--interpreter', interpreter, '--source', source,
                    '--expected-stdout', oracle, '--expected-exit', '0', '--strict',
                    '--work-dir', work / f'{name}-{language}', '--routes', routes,
                    '--timeout', '30', '--compiler-arg=--no-stdlib')

            for name, body, reason in rejected_cases(language):
                source = work / f'{name}.{language}'
                source.write_text(types + body, encoding='utf-8', newline='\n')
                report = json.loads(run(compiler, '--no-stdlib', '--analyze', source, status=1).stdout)
                errors = [d for d in report['diagnostics'] if d['severity'] == 'error']
                if report['success'] or not any(reason in d['message'].lower() for d in errors):
                    raise AssertionError((source, reason, errors))
                target = work / 'protected.nil'
                previous = b'last good build\n'
                for mode in ([], ['--no-typecheck', '--emit-binary-nil']):
                    target.write_bytes(previous)
                    result = run(compiler, '--quiet', '--no-stdlib', '--no-bundle', *mode,
                                 '-o', target, source, status=1)
                    if reason not in result.stderr.lower() or target.read_bytes() != previous:
                        raise AssertionError((source, mode, result.stderr))
                    rejected += 1
    print(f'Ny and Matrix projected aliases and fields passed on {6 if args.native else 4} routes. '
          f'{rejected} failed emissions preserved previous output.')


if __name__ == '__main__':
    main()
