#!/usr/bin/env python3
"""Exercise service paths, test-only replacements and replay across NIL routes."""
from concurrent.futures import ThreadPoolExecutor
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hive import annotation, call, fn, show, unit


def graph():
    @fn(annotations=[annotation('service', 'sample.price')])
    def price(x: 'i64') -> 'i64':
        return x + 1

    @fn(annotations=[annotation('test_provider', 'sample.price')])
    def substitute(x: 'i64') -> 'i64':
        return x + 5

    @fn(annotations=[annotation('test')])
    def invoice() -> 'void':
        show(call('price', 8))

    return unit(price, substitute, invoice)


def services(row):
    report = row['serviceReport']
    assert report['complete'] and not report['unknownCalls'], report
    entries = {item['name']: item for item in report['services']}
    assert len(entries) == len(report['services']), report
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for tool in ('tester', 'compiler', 'interpreter'):
        parser.add_argument('--' + tool, type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    tester, compiler, interpreter = args.tester.resolve(), args.compiler.resolve(), args.interpreter.resolve()
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('NY_', 'NIL_'))}
    target = 'all' if args.llvm == 'ON' else 'vm'
    routes = ['vm', 'native'] if target == 'all' else ['vm']
    base = [compiler, '--quiet', '--no-stdlib']
    checks = 0

    with tempfile.TemporaryDirectory(prefix='niltest services ') as directory:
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

        def report(source, *flags, status=0, command='run'):
            raw = run([tester, command, '--no-stdlib', '--compiler', compiler, '--interpreter', interpreter,
                       '--format', 'json', '--services', *flags, source], status)
            data = json.loads(raw)
            assert not data['errors'], data
            if command == 'run':
                assert [case['route'] for case in data['tests']] == routes, data
                assert all(case['status'] == ('failed' if status else 'passed') for case in data['tests']), data
            return data

        ny = write('shop.ny', '''@intrinsic("time.now")
fn ticks() -> i64
end fn
@service("price.base")
fn base(x: i64) -> i64
    return x + 1
end fn
@service("sample.price")
fn price(x: i64) -> i64
    return base(x)
end fn
@test_provider("sample.price")
fn substitute(x: i64) -> i64
    return x + ticks()
end fn
@service("bill.label")
fn label() -> text
    return "live"
end fn
@test_provider("bill.label")
fn local_label() -> text
    return "test-only label"
end fn
fn amount(x: i64) -> i64
    return price(x)
end fn
@test
@generate(100)
fn invoice(x: i64) -> void
    println(label())
    println(amount(x))
    assert.less_than(amount(x), 50)
end fn
fn main() -> i32
    println(amount(8))
    return 0
end fn
''')
        # Reachability is specific to the entry point, even for a source
        # containing test-only code, an unrelated clock and multiple services.
        program = json.loads(run([*base, '--services', ny]))
        assert program['schema'] == 'nil.services.v1' and program['root'] == 'main', program
        real = services(program)
        assert set(real) == {'price.base', 'sample.price'}, real
        assert real['price.base']['path'] == ['main', 'amount', 'price', 'base'], real
        assert all(item['provider'] == 'default' for item in real.values()), real
        assert not (work / 'shop.nil').exists()
        plain, = json.loads(run([*base, '--test-list', ny]))['tests']
        assert 'serviceReport' not in plain, plain
        original, = report(ny, command='list')['tests']
        assert original['id'] == plain['id'], original
        assert set(services(original)) == {'price.base', 'sample.price', 'bill.label'}, original

        # A substituted dependency introduces a clock and removes the old
        # dependency. No other test build of these sources may see that choice.
        selected = ['--provider', 'sample.price', '--provider', 'bill.label', '--clock-ms', '7']
        configured, = report(ny, *selected, command='list')['tests']
        deps = services(configured)
        assert set(deps) == {'time.now', 'sample.price', 'bill.label'}, deps
        assert deps['sample.price']['provider'] == 'substitute', deps
        assert deps['sample.price']['path'] == ['invoice', 'amount', 'price'], deps
        assert deps['bill.label']['provider'] == 'local_label', deps
        assert deps['time.now']['provider'] == 'fixed', deps
        assert deps['time.now']['path'][:3] == ['invoice', 'amount', 'price'], deps
        assert configured['id'] == plain['id'], configured
        trial = ['--trials', '1', '--target', target, '--no-shrink']
        with ThreadPoolExecutor(max_workers=2) as pool:
            unmodified = pool.submit(report, ny, *trial)
            replaced = pool.submit(report, ny, *trial, *selected, status=1)
            default, failed = unmodified.result(), replaced.result()
        for case in default['tests']:
            assert case['stdout'].splitlines() == ['live', '45'], case
            assert case['serviceReport'] == original['serviceReport'], case
            assert case['property']['replay'].startswith('np1.'), case
        providers = ['bill.label', 'sample.price']
        assert failed['providers'] == providers, failed
        token = failed['tests'][0]['property']['replay']
        assert token == f"np2.{plain['id']}.{target}.7.0.0.100.44:bill.label,sample.price", token
        replay = report(ny, '--replay', token, status=1)
        assert replay['providers'] == providers and replay['clockMs'] == '7', replay
        for case in failed['tests'] + replay['tests']:
            assert case['stdout'].splitlines() == ['test-only label', '51'], case
            assert 'assertion failed:' in case['stderr'], case
            assert case['serviceReport'] == configured['serviceReport'], case
            assert case['property']['replay'] == token, case

        artifact = work / 'shop.nil'
        run([*base, '--no-bundle', '-o', artifact, ny])
        assert run([interpreter, '--no-ai', artifact]).splitlines() == ['9']
        for marker in (b'substitute', b'local_label', b'test-only label', b'@test_provider'):
            assert marker not in artifact.read_bytes(), marker

        matrix = write('shop.matrix', '''book sample.shop
@service("sample.price")
price receives x as number returns number begin paragraph
    give x plus 1
end paragraph
@test_provider("sample.price")
substitute receives x as number returns number begin paragraph
    give x plus 5
end paragraph
@test
invoice begin paragraph
    say price with 8
end paragraph
''')
        for source in (matrix, write('shop.hvb', graph())):
            for flags, output, provider in (([], '9', 'default'), (['--provider', 'sample.price'], '13', 'substitute')):
                for case in report(source, '--target', target, *flags)['tests']:
                    assert case['stdout'].splitlines() == [output], case
                    price = services(case)['sample.price']
                    assert price['provider'] == provider and price['path'][-1].endswith('price'), price

        # Startup is common to both roots. The worker belongs to main only.
        worker = write('worker.ny', """@service("pricing.base")
fn startup() -> i64
    return 1
end fn
let initial: i64 = startup()
@service("pricing.worker")
@effects(none)
fn worker(x: i64) -> i64
    return x + 1
end fn
fn main() -> i32
    let items: array<i64> = [initial]
    let values = parallel_map(worker, items)
    println(values[0])
    return 0
end fn
@test
fn initialize() -> void
    println(initial)
end fn
""")
        main_services = services(json.loads(run([*base, '--services', worker])))
        assert main_services['pricing.worker']['path'] == ['main', 'worker'], main_services
        assert main_services['pricing.base']['path'] == ['main', '__globals_init__', 'startup'], main_services
        startup, = report(worker, command='list')['tests']
        assert set(services(startup)) == {'pricing.base'}, startup

        # An indirect call cannot establish that all services are known.
        indirect = write('indirect.ny', '''@service("sample.price")
fn price(x: i64) -> i64
    return x + 1
end fn
fn caller(callback: fn(i64) -> i64) -> i64
    return callback(8)
end fn
fn main() -> i32
    println(caller(price))
    return 0
end fn
''')
        unknown = json.loads(run([*base, '--services', indirect]))['serviceReport']
        assert not unknown['complete'], unknown
        assert any(item['reason'] and item['path'][:2] == ['main', 'caller']
                   for item in unknown['unknownCalls']), unknown

        # The call graph can contain a cycle. Prefer the shorter witness
        # and make the traversal limit explicit instead of omitting a service.
        chain = ['@service("chain.last")', 'fn leaf() -> i64', '    return 1', 'end fn']
        for i in range(135):
            callee = 'leaf' if i == 0 else f'link_{i - 1}'
            chain += [f'fn link_{i}() -> i64', f'    return {callee}()', 'end fn']
        chain += ['fn main() -> i32', '    println(link_134())', '    return 0', 'end fn']
        deep = write('chain.ny', '\n'.join(chain) + '\n')
        truncated = json.loads(run([*base, '--services', deep]))['serviceReport']
        assert not truncated['complete'] and any('limit' in item['reason']
                                                for item in truncated['unknownCalls']), truncated
        chain[2] = '    return link_1()'
        chain.insert(-2, '    println(leaf())')
        cycle = write('cycle.ny', '\n'.join(chain) + '\n')
        shortest = services(json.loads(run([*base, '--services', cycle])))
        assert shortest['chain.last']['path'] == ['main', 'leaf'], shortest

        # The selected implementation must satisfy the original effect
        # ceiling. A valid signature alone cannot authorize output.
        restricted = write('effects.ny', """@service("sample.price")
@effects(none)
fn price(x: i64) -> i64
    return x + 1
end fn
@test_provider("sample.price")
fn substitute(x: i64) -> i64
    println(x)
    return x
end fn
@test
fn invoice() -> void
    println(price(8))
end fn
""")
        run([*base, '--test-list', restricted])
        for mode in (['--test-list'], ['--test', '--no-bundle', '-o', artifact]):
            run([*base, *mode, '--test-provider', 'sample.price', restricted], 1)

        # Replay tokens are canonical data, never an additional option source.
        for suffix in ('', 'bill.label,', 'bill.label,bill.label', 'sample.price,bill.label',
                       'time.now', 'a..b', '--provider', 'a,b,c,d,e,f,g,h,i'):
            run([tester, 'run', '--replay', token.split(':')[0] + ':' + suffix, ny], 2)
        run([tester, 'run', '--replay', token, '--provider', 'sample.price', ny], 2)
        for name in ('', '1abc', 'a.2b', '.x', 'x.', 'x..y', 'Upper', 'x-y', 'x' * 64, 'time.now'):
            run([*base, '--test-list', '--test-provider', name, ny], 1)
            run([tester, 'list', '--provider', name, ny], 2)
        pick = ['--test-provider', 'sample.price']
        for flags in ([*pick, *pick], ['--test-provider', 'unknown'], ['--test-provider', 'price.base']):
            run([*base, '--test-list', *flags, ny], 1)
        run([tester, 'list', '--provider', 'sample.price', '--provider', 'sample.price', ny], 2)
        run([*base, '--services', *pick, ny], 1)
        run([*base, '--no-bundle', '-o', artifact, *pick, ny], 1)
        run([*base, '--test', '--services', '--no-bundle', '-o', artifact, ny], 1)

        first = write('first.ny', '@service("pair.id")\nfn original() -> i64\n return 1\nend fn\n')
        second = write('second.ny', '@test_provider("pair.id")\nfn alternate() -> i64\n return 2\nend fn\n')
        run([*base, '--test-list', '--test-provider', 'pair.id', first, second], 1)
        for kind, code in (
            ('method', 'class Account\n @service("x")\n fn balance() -> i64\n return 1\n end fn\nend class'),
            ('body', 'fn balance() -> i64\n @test_provider("x")\n return 1\nend fn'),
            ('value', '@service("x")\nlet amount: i64 = 7'),
        ):
            misplaced = write(kind + '.ny', code + '\n')
            failure = json.loads(run([compiler, '--no-stdlib', '--analyze', misplaced], 1))
            assert any('ervice annotation' in d['message'] for d in failure['diagnostics']), failure

        inline = write('inline.matrix', """book misplaced
pricing begin paragraph
    note test-provider "sample.price"
    detail begin test
        expect yes
    end test
end paragraph
""")
        bad_inline = json.loads(run([compiler, '--no-stdlib', '--analyze', inline], 1))
        assert any('ervice annotation' in d['message'] for d in bad_inline['diagnostics']), bad_inline

        source = ny.read_text()
        # Analysis and test builds expose the same callable surface. The
        # implementation label is never an alternate way to call the fake.
        reference = write('reference.ny', source.replace('return price(x)', 'return substitute(x)'))
        invalid_reference = json.loads(run([compiler, '--no-stdlib', '--analyze', reference], 1))
        assert any('substitute' in d['message'] for d in invalid_reference['diagnostics']), invalid_reference
        for flags in ([], pick):
            run([*base, '--test-list', *flags, reference], 1)
        invalid = [source.replace('substitute(x: i64)', 'substitute(x: i32)'),
                   source.replace('fn substitute', 'pub fn substitute'),
                   source.replace('fn substitute', '@test_provider("sample.price")\nfn substitute'),
                   source.replace('sample.price', 'sample..price'),
                   source.replace('sample.price', 'time.now'),
                   source.replace('@test_provider("sample.price")', '@test_provider("elsewhere")'),
                   source.replace('@service("sample.price")', '@service("price.base")')]
        for index, text in enumerate(invalid):
            bad = write(f'invalid-{index}.ny', text)
            for mode in (['--test-list'], ['--test', '--no-bundle', '-o', artifact]):
                artifact.write_bytes(b'previous build')
                run([*base, *mode, bad], 1)
                assert artifact.read_bytes() == b'previous build', bad
    print(f'{checks} service checks passed on {target}')


if __name__ == '__main__':
    main()
