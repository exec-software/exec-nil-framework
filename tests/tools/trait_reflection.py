#!/usr/bin/env python3
"""Check the source locations and ownership of trait member reflection."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]


def check_members(reflection, source):
    assert reflection['semantic_checked'] and not reflection['truncated']
    declarations = reflection['declarations']
    owners = {d['name']: d for d in declarations if d['kind'] in ('trait', 'implementation')}
    assert set(owners) == {'Iterator', 'Timeline', 'Beacon'}, owners
    associated = reflection['associated_types']
    assert len(associated) == 3
    bindings = {declarations[t['owner_id']]['name']: t['type'] for t in associated}
    assert bindings == {'Iterator': None, 'Timeline': 'i64', 'Beacon': 'bool'}, bindings
    lines = source.splitlines()
    for item in associated:
        assert item['name'] == 'Item' and item['line'] > 0
        assert lines[item['line'] - 1].strip().startswith('type Item'), item

    functions = {(d['parent_id'], d['name']): d['line'] for d in declarations
                 if d['kind'] == 'function' and d['parent_id'] >= 0}
    expected = {'Iterator': {'current', 'advance', 'stride', 'take'},
                'Timeline': {'current', 'advance', 'stride'}, 'Beacon': {'current', 'advance'}}
    for name, methods in expected.items():
        assert {m for owner, m in functions if owner == owners[name]['id']} == methods, functions
    defaults = reflection['trait_defaults']
    assert len(defaults) == 5
    assert {(declarations[m['owner_id']]['name'], m['name']) for m in defaults} == {
        ('Iterator', 'stride'), ('Iterator', 'take'), ('Timeline', 'take'),
        ('Beacon', 'stride'), ('Beacon', 'take')}
    for method in defaults:
        owner = declarations[method['owner_id']]
        assert method['inherited'] == (owner['kind'] == 'implementation')
        expected_line = (owner['line'] if method['inherited'] else
                         functions[owner['id'], method['name']])
        assert method['line'] == expected_line > 0, method


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    compiler = parser.parse_args().compiler.resolve(strict=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    with tempfile.TemporaryDirectory(prefix='nil-trait-reflection-') as temp:
        work = Path(temp)

        def analyze(path):
            result = subprocess.run([compiler, '--analyze', '--no-stdlib', '-I', work, path], cwd=work,
                                    env=env, text=True, stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=30)
            if result.returncode:
                raise AssertionError((path, result.returncode, result.stderr, result.stdout[:1800]))
            return json.loads(result.stdout)['reflection']

        for language in ('ny', 'matrix'):
            sample = ROOT / 'examples/traits' / f'iterator.{language}'
            source = sample.read_text(encoding='utf-8')
            check_members(analyze(sample), source)
            # The owning file has no reliable local lines for expanded source.
            (work / 'iterator.fragment').write_text(source, encoding='utf-8')
            entry = work / f'entry.{language}'
            entry.write_text('@include "iterator.fragment"\n', encoding='utf-8')
            expanded = analyze(entry)
            for key, count in (('associated_types', 3), ('trait_defaults', 5)):
                assert len(expanded[key]) == count and all(m['line'] == 0 for m in expanded[key])
        # A Ny default copied into a Matrix book must not borrow the trait's
        # line number for the receiving file or create a second source method.
        provider = work / 'probe.ny'
        provider.write_text("""module probe
pub trait Reader
    type Item
    fn current(self) -> Item
    fn sample(self) -> Item
        return self.current()
    end fn
end trait
""", encoding='utf-8')
        consumer = work / 'client.matrix'
        consumer.write_text("""book client
read everything from probe
Stream begin record
    field raw as number
end record
Stream provides Reader begin implementation
    type Item is number
    current returns number begin paragraph
        give my raw
    end paragraph
end implementation
main returns number begin paragraph
    value data is build Stream with raw being 17
    say data.sample with nothing
    give 0
end paragraph
""", encoding='utf-8')
        mixed = analyze(consumer)
        owners = mixed['declarations']
        assert [(Path(d['source_path']).name, d['line']) for d in owners
                if d['name'] == 'sample'] == [('probe.ny', 5)]
        assert {(Path(owners[m['owner_id']]['source_path']).name, m['line'], m['inherited'])
                for m in mixed['trait_defaults']} == {('probe.ny', 5, False), ('client.matrix', 6, True)}
    print('Ny and Matrix trait reflection preserves source ownership and expanded locations.')


if __name__ == '__main__':
    main()
