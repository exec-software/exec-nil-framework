#!/usr/bin/env python3
"""Test associated types and default bodies in Ny and Matrix, including imports."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]

# The generic body must accept a value produced by the same cursor and reject
# an arbitrary substitution, independent of which concrete caller comes first.
PROJECTIONS = {
    'ny': """trait Cursor
    type Item
    fn current(self) -> Item
    fn echo(self, sample: Self::Item) -> Item
end trait

struct Window
    raw: i64
end struct

impl Cursor for Window
    type Item = i64
    fn current(self) -> i64
        return self.raw
    end fn
    fn echo(self, sample: i64) -> i64
        return sample
    end fn
end impl

fn first<T: Cursor>(reader: T) -> T::Item
    return reader.echo(reader.current())
end fn

fn main() -> i32
    let window = Window { raw: 41 }
    let result: Window::Item = first<Window>(window)
    println(result + 1)
    return 0
end fn
""",
    'matrix': """book checks.projections
Cursor begin contract
    type Item
    current returns Item
    echo receives sample as Item returns Item
end contract

Window begin record
    field raw as number
end record

Window provides Cursor begin implementation
    type Item is number
    current returns number begin paragraph
        give my raw
    end paragraph
    echo receives sample as number returns number begin paragraph
        give sample
    end paragraph
end implementation

first of type T meeting Cursor receives reader as T returns T.Item begin paragraph
    give reader.echo with (reader.current with nothing)
end paragraph

main returns override integer begin paragraph
    value pane is build Window with raw being 41
    value result as Window.Item is first of Window with pane
    say result plus 1
    give 0
end paragraph
""",
}

# Self here denotes the implementing type, even though no instance exists
# when the inherited factory calls the required associated method.
FACTORIES = {
    'ny': """trait Factory
    type Item
    fn create(x: Item) -> Self
    fn one(x: Item) -> Self
        return Self.create(x)
    end fn
end trait
struct Widget
    raw: i64
end struct
impl Factory for Widget
    type Item = i64
    fn create(x: i64) -> Widget
        return Widget { raw: x }
    end fn
end impl
fn main() -> i32
    let data = Widget.one(17)
    println(data.raw)
    return 0
end fn
""",
    'matrix': """book checks.factories
Factory begin contract
    type Item
    create receives x as Item without receiver returns Self
    one receives x as Item without receiver returns Self begin paragraph
        give Self.create with x
    end paragraph
end contract
Widget begin record
    field raw as number
end record
Widget provides Factory begin implementation
    type Item is number
    create receives x as number without receiver returns Widget begin paragraph
        give build Widget with raw being x
    end paragraph
end implementation
main returns override integer begin paragraph
    value data is Widget.one with 17
    say data.raw
    give 0
end paragraph
""",
}

# The bounded parameter calls an inherited default, which in turn calls a
# required mutable method. Each call must check its own receiver binding.
MUTABLE_RECEIVERS = {
    'ny': """trait Counting
    fn advance(mut self) -> i64
    fn next_value(mut self) -> i64
        return self.advance()
    end fn
end trait
struct Counter
    raw: i64
end struct
impl Counting for Counter
    fn advance(mut self) -> i64
        self.raw = self.raw + 1
        return self.raw
    end fn
end impl
fn read_next<T: Counting>(mut reader: T) -> i64
    return reader.next_value()
end fn
fn main() -> i32
    let mut data = Counter { raw: 41 }
    println(read_next<Counter>(data))
    println(data.raw)
    return 0
end fn
""",
    'matrix': """book checks.receivers
Counting begin contract
    advance on mutable receiver returns number
    next_value on mutable receiver returns number begin paragraph
        give my advance with nothing
    end paragraph
end contract
Counter begin record
    field raw as number
end record
Counter provides Counting begin implementation
    advance on mutable receiver returns number begin paragraph
        set my raw to my raw plus 1
        give my raw
    end paragraph
end implementation
read_next of type T meeting Counting receives mutable reader as T returns number begin paragraph
    give reader.next_value with nothing
end paragraph
main returns override integer begin paragraph
    variable data is build Counter with raw being 41
    say read_next of Counter with data
    say data.raw
    give 0
end paragraph
""",
}

# Specialize a method with its own bounded receiver and an item binding
# that is itself a parameter of a generic record. Both nested record layouts
# must be concrete when NIL is lowered to native code.
GENERIC_IMPL = {
    'ny': """trait Cursor
    type Item
    fn current(self) -> Item
end trait

struct Packet<A>
    raw: A
end struct

impl<A> Cursor for Packet<A>
    type Item = A
    fn current(self) -> A
        return self.raw
    end fn
end impl

struct Reader<T>
    queued: T
end struct

impl<T: Cursor> Reader<T>
    fn first(self) -> T::Item
        return self.queued.current()
    end fn
end impl

fn main() -> i32
    let data = Packet<i64> { raw: 42 }
    let batch = Reader<Packet<i64>> { queued: data }
    let result: i64 = batch.first()
    println(result)
    return 0
end fn
""",
    'matrix': """book checks.generic
Cursor begin contract
    type Item
    current returns Item
end contract

Packet of type A begin record
    field raw as A
end record

Packet of type A provides Cursor begin implementation
    type Item is A
    current returns A begin paragraph
        give my raw
    end paragraph
end implementation

Reader of type T begin record
    field queued as T
end record

Reader of type T meeting Cursor begin implementation
    first returns T.Item begin paragraph
        give my queued.current with nothing
    end paragraph
end implementation

main returns override integer begin paragraph
    value data is build Packet of number with raw being 42
    value batch is build Reader of Packet of number with queued being data
    value result as number is batch.first with nothing
    say result
    give 0
end paragraph
""",
}

# Import in both directions. A default method on an exported contract is
# callable from the consumer, even after removing the original source file.
PROVIDER = {
    'ny': """module probes
pub trait Gauge<T>
    fn level(self) -> T
    fn sample(self) -> T
        return self.level()
    end fn
end trait
pub struct Sensor
    raw: i64
end struct
impl Gauge<i64> for Sensor
    fn level(self) -> i64
        return self.raw
    end fn
end impl
pub fn get_probe() -> Sensor
    return Sensor { raw: 27 }
end fn
""",
    'matrix': """book probes
public Gauge of type T begin contract
    level returns T
    sample returns T begin paragraph
        give my level with nothing
    end paragraph
end contract
public Sensor begin record
    field raw as number
end record
Sensor provides Gauge of number begin implementation
    level returns number begin paragraph
        give my raw
    end paragraph
end implementation
public get_probe returns Sensor begin paragraph
    give build Sensor with raw being 27
end paragraph
""",
}

CONSUMER = {
    'ny': """import probes
fn main() -> i32
    let probe = probes::get_probe()
    println(probe.sample())
    return 0
end fn
""",
    'matrix': """book consumer
read probes
main returns override integer begin paragraph
    value probe is probes::get_probe with nothing
    say probe.sample with nothing
    give 0
end paragraph
""",
}


# The private helper belongs to the default's declaration module. A same-name
# helper in the module supplying the implementation must never capture it.
FEES = {
    'ny': """module fees
fn rate() -> i64
    return 12
end fn
pub trait Pricing
    fn price(self) -> i64
        return rate()
    end fn
end trait
""",
    'matrix': """book fees
rate returns number begin paragraph
    give 12
end paragraph
public Pricing begin contract
    price returns number begin paragraph
        give rate with nothing
    end paragraph
end contract
""",
}

SHOP = {
    'ny': """module shop
import fees
fn rate() -> i64
    return 99
end fn
struct Cart
    id: i64
end struct
impl fees::Pricing for Cart
end impl
fn main() -> i32
    let cart = Cart { id: 3 }
    println(cart.price())
    return 0
end fn
""",
    'matrix': """book shop
read fees
rate returns number begin paragraph
    give 99
end paragraph
Cart begin record
    field id as number
end record
Cart provides fees.Pricing begin implementation
end implementation
main returns override integer begin paragraph
    value basket is build Cart with id being 3
    say basket.price with nothing
    give 0
end paragraph
""",
}


def rejected_cases(language):
    ny = language == 'ny'
    binding = 'type Item = i64' if ny else 'type Item is number'
    narrow = 'i32' if ny else 'override integer'
    parameter = 'sample: i64' if ny else 'sample as number'
    concrete = 'fn current(self) -> i64' if ny else 'current returns number'
    projection = 'T::Item' if ny else 'T.Item'
    argument = 'reader.current()' if ny else '(reader.current with nothing)'
    cases = (
        ('missing', binding, '', 'missing associated type'),
        ('invalid-type', binding, binding.rsplit(' ', 1)[0] + ' Missing', 'invalid binding'),
        ('unknown', binding, binding.replace('Item', 'Other'), 'unknown associated type'),
        ('duplicate-binding', binding, binding + '\n    ' + binding, 'duplicate associated type'),
        ('duplicate-member', 'type Item\n', 'type Item\n    type Item\n', 'duplicate associated type'),
        ('wrong-width', concrete, concrete.rsplit(' ', 1)[0] + ' ' + narrow, 'incompatible return type'),
        ('wrong-parameter', parameter, parameter.rsplit(' ', 1)[0] + ' ' + narrow, 'incompatible parameter'),
        ('unknown-projection', projection, projection.replace('Item', 'Missing'), 'unknown associated type'),
        ('wrong-argument', argument, '"wrong"', 'argument'),
    )
    for name, before, after, reason in cases:
        assert PROJECTIONS[language].count(before) == 1, name
        yield name, PROJECTIONS[language].replace(before, after), reason

    # A short projection can't silently pick the first of two contracts.
    conflict = ('trait Other\ntype Item\nend trait\nimpl Other for Window\ntype Item = bool\nend impl\n'
                if ny else 'Other begin contract\ntype Item\nend contract\n'
                'Window provides Other begin implementation\ntype Item is boolean\nend implementation\n')
    yield 'ambiguous', PROJECTIONS[language] + conflict, 'ambiguous associated type'

    # An invalid generic template cannot hide behind a valid override or
    # escape checking when there are no implementations in the program.
    default = 'return self.level()' if ny else 'give my level with nothing'
    invalid = 'return "wrong"' if ny else 'give "wrong"'
    main = ('fn main() -> i32\nreturn 0\nend fn\n' if ny else
            'main returns override integer begin paragraph\ngive 0\nend paragraph\n')
    program = PROVIDER[language].replace(default, invalid)
    trait = program.split('pub struct' if ny else 'public Sensor')[0]
    close = 'end impl' if ny else 'end implementation'
    override = ('fn sample(self) -> i64\nreturn 35\nend fn\n' if ny else
                'sample returns number begin paragraph\ngive 35\nend paragraph\n')
    yield 'default-type', program + main, 'return type mismatch'
    yield 'default-unused', trait + main, 'return type mismatch'
    yield 'default-overridden', program.replace(close, override + close) + main, 'return type mismatch'
    falls_through = 'println(5)' if ny else 'say 5'
    yield 'default-no-return', trait.replace(invalid, falls_through) + main, 'without returning a value'

    factory = FACTORIES[language].split('struct Widget' if ny else 'Widget begin record')[0]
    yield 'unknown-factory', factory.replace('Self.create', 'Self.missing') + main, 'no associated method'

    receivers = MUTABLE_RECEIVERS[language]
    mutable_self = 'next_value(mut self)' if ny else 'next_value on mutable receiver'
    ordinary_self = 'next_value(self)' if ny else 'next_value'
    mutable_param = 'mut reader: T' if ny else 'mutable reader as T'
    ordinary_param = 'reader: T' if ny else 'reader as T'
    # Even an unused default is checked without a concrete implementation.
    abstract = receivers.split('struct Counter' if ny else 'Counter begin record')[0]
    yield 'immutable-self', abstract.replace(mutable_self, ordinary_self) + main, 'requires a mutable receiver'
    yield 'immutable-bound', receivers.replace(mutable_param, ordinary_param), 'requires a mutable receiver'
    # No defaults or associated types here to force checking for --no-typecheck.
    required = (
        'trait Counting\nfn advance(mut self) -> i64\nend trait\n'
        'fn next_one<T: Counting>(reader: T) -> i64\nreturn reader.advance()\nend fn\n' if ny else
        'book checks.required\nCounting begin contract\nadvance on mutable receiver returns number\nend contract\n'
        'next_one of type T meeting Counting receives reader as T returns number begin paragraph\n'
        'give reader.advance with nothing\nend paragraph\n')
    yield 'immutable-required', required + main, 'requires a mutable receiver'

    # An associated type is opaque until specialization. The same member
    # name does not make two independent receiver types interchangeable.
    prefix = PROJECTIONS[language].split('fn first' if ny else 'first of type')[0]
    if ny:
        mismatch = 'fn mix<T: Cursor, U: Cursor>(reader: T) -> U::Item\nreturn reader.current()\nend fn\n'
        arithmetic = 'fn bad<T: Cursor>(reader: T) -> T::Item\nreturn reader.current() / reader.current()\nend fn\n'
        unbound = 'fn bad<T>(reader: T::Item) -> T::Item\nreturn reader\nend fn\n'
        collision = 'impl Sensor\n' + override + 'end impl\n'
    else:
        mismatch = ('mix of type T meeting Cursor, type U meeting Cursor receives reader as T returns U.Item '
                    'begin paragraph\ngive reader.current with nothing\nend paragraph\n')
        arithmetic = ('bad of type T meeting Cursor receives reader as T returns T.Item begin paragraph\n'
                      'give (reader.current with nothing) plus (reader.current with nothing)\nend paragraph\n')
        unbound = ('book checks.unbounded\nbad of type T receives reader as T.Item returns T.Item begin paragraph\n'
                   'give reader\nend paragraph\n')
        collision = 'Sensor begin implementation\n' + override + 'end implementation\n'
    yield 'wrong-owner', prefix + mismatch + main, 'return type mismatch'
    yield 'opaque-operator', prefix + arithmetic + main, 'concrete associated type'
    yield 'unbounded', unbound + main, 'unknown associated type'
    yield 'ambiguous-default', PROVIDER[language] + collision + main, 'ambiguous default method'

    if ny:
        constrained = GENERIC_IMPL['ny'].replace('impl<A>', 'trait Marker\nend trait\nimpl<A: Marker>')
        constrained = constrained.replace('let result: i64 = batch.first()', 'let result: i64 = data.current()')
        yield 'bound-on-receiver', constrained, 'does not implement trait'
        constrained_binding = ('trait Marker\nend trait\nstruct Box<X: Marker>\nvalue: X\nend struct\n'
                               'trait Value\ntype Item\nend trait\nstruct Unit\nid: i64\nend struct\n'
                               'impl Value for Unit\ntype Item = Box<i64>\nend impl\n')
        yield 'bound-on-binding', constrained_binding + main, 'does not implement required trait'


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
    with tempfile.TemporaryDirectory(prefix='nil-trait-members-') as temp:
        work = Path(temp).resolve()

        def run(*cmd, status=0):
            cp = subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                text=True, capture_output=True, timeout=120)
            if cp.returncode != status:
                raise AssertionError((cmd, cp.returncode, cp.stdout[:1800], cp.stderr[-1800:]))
            return cp

        def execute(source, expected, *flags):
            oracle = work / 'expected.stdout'
            oracle.write_text(expected, encoding='utf-8', newline='\n')
            run(sys.executable, ROOT / 'tests/routes/ny_route_matrix.py',
                '--compiler', compiler, '--interpreter', interpreter, '--source', source,
                '--expected-stdout', oracle, '--expected-exit', '0', '--strict',
                '--work-dir', work / source.name.replace('.', '-'), '--routes', routes,
                '--timeout', '30', *('--compiler-arg=' + flag for flag in flags))

        def reject(source, reason, *flags, imported=False):
            nonlocal rejected
            base = [compiler, '--no-stdlib', *flags]
            report = json.loads(run(*base, '--analyze', source, status=1).stdout)
            errors = [d for d in report['diagnostics'] if d['severity'] == 'error']
            if report['success'] or not any(
                reason in d['message'].lower() and
                (imported or (d['start'] is not None and d['path'] and Path(d['path']) == source))
                for d in errors
            ):
                raise AssertionError((source, reason, errors))
            target = work / 'protected.nil'
            previous = b'last good build\n'
            for mode in ([], ['--no-typecheck', '--emit-binary-nil']):
                target.write_bytes(previous)
                result = run(*base, '--quiet', '--no-bundle', *mode, '-o', target, source, status=1)
                if reason not in result.stderr.lower() or target.read_bytes() != previous:
                    raise AssertionError((source, mode, result.stderr))
                rejected += 1

        for language in ('ny', 'matrix'):
            sample = ROOT / 'examples/traits' / f'iterator.{language}'
            execute(sample, '125\n625\n1125\n')
            for name in ('associated-types', 'trait-defaults'):
                off = '--no-' + name
                reject(sample, off, '--' + name, off)
            generic = work / f'projection.{language}'
            generic.write_text(PROJECTIONS[language], encoding='utf-8', newline='\n')
            execute(generic, '42\n', '--no-associated-types', '--associated-types', '--no-trait-defaults')
            factory = work / f'factory.{language}'
            factory.write_text(FACTORIES[language], encoding='utf-8', newline='\n')
            execute(factory, '17\n')
            receivers = work / f'receivers.{language}'
            receivers.write_text(MUTABLE_RECEIVERS[language], encoding='utf-8', newline='\n')
            execute(receivers, '42\n42\n')
            nested = work / f'nested.{language}'
            nested.write_text(GENERIC_IMPL[language], encoding='utf-8', newline='\n')
            execute(nested, '42\n')
            if language == 'ny':
                generic_factory = work / 'generic-factory.ny'
                program = FACTORIES[language].replace('struct Widget', 'struct Widget<T>')
                program = program.replace('raw: i64', 'raw: T').replace('impl Factory for Widget',
                                                                        'impl<T> Factory for Widget<T>')
                program = program.replace('type Item = i64', 'type Item = T')
                program = program.replace('create(x: i64) -> Widget', 'create(x: T) -> Widget<T>')
                program = program.replace('return Widget {', 'return Widget<T> {')
                program = program.replace('Widget.one', 'Widget<i64>.one')
                generic_factory.write_text(program, encoding='utf-8', newline='\n')
                execute(generic_factory, '17\n')
                renamed = GENERIC_IMPL[language].replace('impl<A> Cursor for Packet<A>',
                                                       'impl<V> Cursor for Packet<V>')
                renamed = renamed.replace('type Item = A', 'type Item = V').replace('current(self) -> A',
                                                                                   'current(self) -> V')
                renamed = renamed.replace('batch.first()', 'data.current()')
                changed = work / 'renamed.ny'
                changed.write_text(renamed, encoding='utf-8', newline='\n')
                execute(changed, '42\n')
            for name, program, reason in rejected_cases(language):
                bad = work / f'{name}.{language}'
                bad.write_text(program, encoding='utf-8', newline='\n')
                reject(bad, reason)

            library = work / ('library-' + language)
            library.mkdir()
            other = 'matrix' if language == 'ny' else 'ny'
            provider = library / f'probes.{language}'
            consumer = library / f'consumer.{other}'
            provider.write_text(PROVIDER[language], encoding='utf-8', newline='\n')
            consumer.write_text(CONSUMER[other], encoding='utf-8', newline='\n')
            fees = library / f'fees.{language}'
            shop = library / f'shop.{other}'
            fees.write_text(FEES[language], encoding='utf-8', newline='\n')
            shop.write_text(SHOP[other], encoding='utf-8', newline='\n')
            for form in ('source', 'binary'):
                if form == 'binary':
                    for module in (provider, fees):
                        run(compiler, '--quiet', '--no-stdlib', '--no-bundle', '--emit-library',
                            '--emit-binary-nil', '-o', module.with_suffix('.nil'), module)
                        module.unlink()
                execute(shop, '12\n', '-I', str(library))
                result = library / 'consumer.nil'
                run(compiler, '--quiet', '--no-stdlib', '--no-bundle', '-I', library,
                    '--no-trait-defaults', '--trait-defaults', '--no-associated-types',
                    '-o', result, consumer)
                assert run(interpreter, '--no-ai', result).stdout == '27\n'
                reject(consumer, '--no-trait-defaults', '-I', library, '--no-trait-defaults', imported=True)
    print(f'Ny and Matrix trait members passed on {6 if args.native else 4} routes. '
          f'{rejected} failed emissions preserved previous output.')


if __name__ == '__main__':
    main()
