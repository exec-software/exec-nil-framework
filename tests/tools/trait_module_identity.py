#!/usr/bin/env python3
"""Keep generic implementations and trait defaults local to their defining modules."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]

# Each module declares its own Cursor and Packet, instantiates Packet<i64>
# and calls the default through a public wrapper. Only the module identity
# distinguishes the two instantiations, even when Item has the same type.
PROVIDER = {
    'ny': """module {module}
pub trait Cursor
    type Item
    fn current(self) -> Item
    fn peek(self) -> Item
        return self.current()
    end fn
end trait
pub struct Packet<A>
    payload: A
end struct
impl<A> Cursor for Packet<A>
    type Item = {item}
    fn current(self) -> {item}
        return {value}
    end fn
end impl
pub fn demo() -> {item}
    let packet = Packet<i64> {{ payload: 0 }}
    return packet.peek()
end fn
""",
    'matrix': """book {module}
public Cursor begin contract
    type Item
    current returns Item
    peek returns Item begin paragraph
        give my current with nothing
    end paragraph
end contract
public Packet of type A begin record
    field payload as A
end record
Packet of type A provides Cursor begin implementation
    type Item is {item}
    current returns {item} begin paragraph
        give {value}
    end paragraph
end implementation
public demo returns {item} begin paragraph
    value parcel is build Packet of number with payload being 0
    give parcel.peek with nothing
end paragraph
""",
}

CONSUMER = {
    'ny': """import {first}
import {second}
fn main() -> i32
    println(alpha::demo())
    println(beta::demo())
    return 0
end fn
""",
    'matrix': """book consumer
read {first}
read {second}
main returns override integer begin paragraph
    say alpha::demo with nothing
    say beta::demo with nothing
    give 0
end paragraph
""",
}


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

    with tempfile.TemporaryDirectory(prefix='nil-trait-modules-') as temp:
        work = Path(temp).resolve()

        # Matrix folds packet and Packet to one name. Catch this at the
        # binding, before a method call can lose its receiver in lowering.
        collision = work / 'collision.matrix'
        text = PROVIDER['matrix'].format(module='collision', item='number', value='17')
        text = text.replace('parcel', 'packet')
        collision.write_text(text, encoding='utf-8', newline='\n')
        cp = subprocess.run([compiler, '--analyze', '--no-stdlib', collision], cwd=work, env=env,
                            stdin=subprocess.DEVNULL, text=True, capture_output=True, timeout=30)
        assert cp.returncode == 1, (cp.returncode, cp.stdout[:1000], cp.stderr[:1000])
        report = json.loads(cp.stdout)
        assert not report['success'] and any(
            d['severity'] == 'error' and d['start'] == text.index('packet is build') and
            d['length'] == len('packet') and "declared as 'Packet'" in d['message']
            for d in report['diagnostics']), report['diagnostics']

        for language, number in (('ny', 'i64'), ('matrix', 'number')):
            for item, value, expected in ((number, '41', '41'), ('text', '"forty-one"', 'forty-one')):
                library = work / f'{language}-{item}'
                library.mkdir()
                for module, kind, result in (('alpha', number, '17'), ('beta', item, value)):
                    provider = library / f'{module}.{language}'
                    provider.write_text(PROVIDER[language].format(module=module, item=kind, value=result),
                                        encoding='utf-8', newline='\n')
                oracle = library / 'expected.stdout'
                oracle.write_text(f'17\n{expected}\n', encoding='utf-8', newline='\n')
                # Keep call order fixed. Swapping imports must not swap which
                # implementation supplies either method body or return type.
                for first, second in (('alpha', 'beta'), ('beta', 'alpha')):
                    source = library / f'{first}_first.{language}'
                    source.write_text(CONSUMER[language].format(first=first, second=second),
                                      encoding='utf-8', newline='\n')
                    cmd = [sys.executable, ROOT / 'tests/routes/ny_route_matrix.py',
                           '--compiler', compiler, '--interpreter', interpreter, '--source', source,
                           '--expected-stdout', oracle, '--expected-exit', '0', '--strict',
                           '--work-dir', library / first, '--routes', routes, '--timeout', '30',
                           '--compiler-arg=--no-stdlib', '--compiler-arg=-I', '--compiler-arg=' + str(library)]
                    cp = subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                        text=True, capture_output=True, timeout=120)
                    if cp.returncode:
                        raise AssertionError((source, cp.returncode, cp.stdout[:1800], cp.stderr[-1800:]))
    print(f'Ny and Matrix trait module identity passed in both import orders on {6 if args.native else 4} routes.')


if __name__ == '__main__':
    main()
