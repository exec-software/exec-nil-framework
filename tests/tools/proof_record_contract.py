#!/usr/bin/env python3
"""Exercise proof capture, independent replay and semantic contract comparison."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


REPO = Path(__file__).resolve().parents[2]
PROOF = [sys.executable, REPO / 'scripts/nilproof.py']
EXAMPLES = REPO / 'examples/proofs'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def program(language, claim, requirement='', guard='', refactor=False):
    # Keep the module identity stable across revisions, languages and paths.
    if language == 'ny':
        clauses = f'    where ({requirement})\n' if requirement else ''
        if claim:
            condition = ' when ' + guard if guard else ''
            clauses += f'    assert property(r, {claim}{condition})\n'
        body = 'let copy = x\n    return copy' if refactor else 'return x'
        return f'''module trial
fn probe(x: i64) -> i64
{clauses}    {body}
end fn
fn main() -> i32
    return 0
end fn
'''
    clauses = f'    requires {requirement}\n' if requirement else ''
    if claim:
        condition = ' provided ' + guard if guard else ''
        clauses += f'    giving r always {claim}{condition}\n'
    body = 'value copy is x\n    give copy' if refactor else 'give x'
    return f'''book trial
probe receives x as number returns number
{clauses}begin paragraph
    {body}
end paragraph
main returns override integer begin paragraph
    give 0
end paragraph
'''


def check_record(record, source):
    assert record['schema'] == 'nil.proof.v1' and record['solver'] == 'Z3'
    assert record['language'] == source.suffix[1:]
    assert record['entry'] == digest(source) and record['entry'] in record['dependencies']
    assert record['dependencies'] == sorted(record['dependencies'])
    assert all(re.fullmatch('[0-9a-f]{64}', value) for value in record['dependencies'])
    for subject in record['subjects']:
        assert subject['kind'] in ('function', 'call')
        assert re.fullmatch('[0-9a-f]{64}', subject['source'])
        nodes = subject['nodes']
        for i, node in enumerate(nodes):
            assert all(type(n) is int and 0 <= n < i for n in node['args']), (i, node)
        for field in ('types', 'requires', 'ensures', 'coverage'):
            if subject['kind'] == 'function':
                assert type(subject[field]) is int and 0 <= subject[field] < len(nodes)
            else:
                assert field not in subject
        assert subject['queries']
        for query in subject['queries']:
            assert type(query['root']) is int and 0 <= query['root'] < len(nodes)
            expected = 'sat' if query['kind'] in ('guard', 'requirement') else 'unsat'
            assert query['expected'] == expected, query


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--solver', type=Path, help='cvc5 executable for independent replay')
    parser.add_argument('--unavailable', action='store_true', help='compiler built without Z3')
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    solver = ['--solver', args.solver.resolve(strict=True)] if args.solver else []
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    common = ['--compiler', compiler, '--no-stdlib']
    analyze = [compiler, '--analyze', '--no-stdlib']
    with tempfile.TemporaryDirectory(prefix='nil-proof-records-') as tmp:
        work = Path(tmp).resolve()

        def run(cmd, status=0, message=None):
            result = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True,
                                    stdin=subprocess.DEVNULL, timeout=60)
            assert result.returncode == status, (cmd, result.returncode, result.stdout[:350], result.stderr[-900:])
            if message:
                assert message in (result.stdout + result.stderr).lower(), (cmd, result.stdout[:350], result.stderr[-900:])
            return result.stdout

        def write(name, text):
            path = work / name
            path.write_text(text, encoding='utf-8', newline='\n')
            return path

        def reject(source, message):
            report = json.loads(run([*analyze, '--proof-record', source], 1, message))
            assert not report['success'] and 'proof_record' not in report
            assert not run([*PROOF, 'record', *common, source], 2)

        def capture(source, *extra):
            text = run([*PROOF, 'record', *common, *extra, source])
            record = json.loads(text)
            check_record(record, source)
            assert str(work) not in text and str(REPO) not in text
            path = write(source.name + '.json', text)
            if solver and record['subjects']:
                count = sum(len(s['queries']) for s in record['subjects'])
                run([*PROOF, 'replay', *common, *extra, *solver, path, source], 0, f'replayed {count} obligation')
            return path, record

        def compare(before, after, status, message):
            run([*PROOF, 'compare', *solver, before, after], status, message)

        profiles = {}
        for language in ('ny', 'matrix'):
            ny = language == 'ny'
            exact = 'r == x' if ny else 'r equals x'
            plain = write('plain.' + language, program(language, ''))
            plain_report = json.loads(run([*analyze, plain]))
            assert plain_report['success'] and 'proof_record' not in plain_report
            baseline = write('base.' + language, program(language, exact))
            export = work / 'protected.ny'
            for flags in (['--source-stdin'], ['--workspace-stdin'], ['--completion-at', '0'],
                          ['--signature-at', '0'], ['--emit-reflection', export]):
                assert not run([*analyze, '--proof-record', *flags, baseline], 2, '--proof-record')
                assert not export.exists()
            if args.unavailable:
                reject(baseline, 'unavailable')
                continue

            # Opt-in data must not change the default analysis response.
            ordinary = json.loads(run([*analyze, '--semantic-index', baseline]))
            assert 'proof_record' not in ordinary
            expanded = json.loads(run([*analyze, '--semantic-index', '--proof-record', baseline]))
            record = expanded.pop('proof_record')
            assert expanded == ordinary
            base, saved = capture(baseline)
            assert saved == record
            subject, = record['subjects']
            assert subject['source'] == digest(baseline) and subject['parameters'] == ['i64']
            assert subject['result'] == 'i64' and subject['name'] == 'trial::probe'
            profiles[language] = base
            other = work / language
            other.mkdir()
            copy = other / baseline.name
            copy.write_bytes(baseline.read_bytes())
            assert json.loads(run([*PROOF, 'record', *common, copy])) == record

            false_claim = 'r > x' if ny else 'r is greater than x'
            impossible = 'x < x' if ny else 'x is less than x'
            reject(write('false.' + language, program(language, false_claim)), 'counterexample')
            reject(write('empty.' + language, program(language, exact, guard=impossible)), 'unsatisfiable')
            reject(write('excluded.' + language, program(language, exact, requirement=impossible)), 'unsatisfiable')

            for example, expected in (
                    ('reservations', {'property', 'guard'}),
                    ('calls', {'property', 'requirement', 'safety'}),
                    ('scan', {'property', 'loop-entry', 'loop-step'})):
                path = EXAMPLES / (example + '.' + language)
                example_record, info = capture(path)
                kinds = {q['kind'] for s in info['subjects'] for q in s['queries']}
                assert expected <= kinds, (example, language, kinds)
                if example == 'scan' and solver:
                    # Keeping the same implementation and the bounds guarantee
                    # must not hide loss of the promised sign of the element.
                    lines = path.read_text(encoding='utf-8').splitlines(keepends=True)
                    sign = 'items[found]' if ny else 'items at found'
                    clause, = [line for line in lines if sign in line]
                    lines.remove(clause)
                    weak_scan, _ = capture(write('bounds.' + language, ''.join(lines)))
                    compare(example_record, weak_scan, 1, 'weaker guarantee')
                    compare(weak_scan, example_record, 0, 'preserved')

            # Includes change the input graph, and the expanded line numbers
            # do not belong to the entry file. Both front ends withhold them.
            inner = write('inner.fragment', program(language, exact))
            outer = write('outer.fragment', '@include "inner.fragment"\n')
            entry = write('included.' + language, '@include "outer.fragment"\n')
            included, snapshot = capture(entry)
            assert snapshot['dependencies'] == sorted(map(digest, (entry, outer, inner)))
            owner, = snapshot['subjects']
            assert owner['line'] == 0 and all(q['line'] == 0 for q in owner['queries'])
            if ny:
                # The warning survives expansion, but neither a borrowed
                # offset nor a proof line may point into the entry file.
                warning = write('warning.ny', '@include "outer.fragment"\n'
                                'fn unused() -> i32\n return 0\n println(1)\nend fn\n')
                report = json.loads(run([*analyze, '--proof-record', warning]))
                diagnostic, = [d for d in report['diagnostics'] if d['code'] == 'NIL2001']
                assert diagnostic['start'] is None and diagnostic['fix'] is None
                assert report['proof_record']['subjects'][0]['line'] == 0
                promoted = json.loads(run([*analyze, '--proof-record', '--warnings-as-errors', warning], 1))
                assert not promoted['success'] and 'proof_record' not in promoted
            if not solver:
                continue
            inner.write_bytes(inner.read_bytes() + b'\n')
            run([*PROOF, 'replay', *common, *solver, included, entry], 1, 'does not match')

            # The implementation returns x throughout. A checker that compares
            # only observed return values would miss all these regressions.
            def revision(label, *params, **options):
                src = write(label + '.' + language, program(language, *params, **options))
                return capture(src)[0]

            refactored = revision('refactored', exact, refactor=True)
            compare(base, refactored, 0, 'preserved')
            narrower = program(language, exact).replace('x: i64', 'x: i32') if ny else (
                program(language, exact).replace('x as number', 'x as override integer'))
            signature, _ = capture(write('narrow.' + language, narrower))
            compare(base, signature, 1, 'incompatible signature')
            weaker = revision('weaker', 'r >= x' if ny else 'r is at least x')
            compare(base, weaker, 1, 'weaker guarantee')
            diff = json.loads(run([*PROOF, 'compare', '--json', *solver, base, weaker], 1))
            assert diff == {
                'schema': 'nil.proof.diff.v1', 'preserved': False,
                'sources_changed': True, 'obligations_changed': True,
                'functions': [{'name': 'trial::probe', 'findings': ['weaker guarantee']}],
            }, diff
            compare(weaker, base, 0, 'preserved')
            restricted = revision('restricted', exact, requirement='x >= 0' if ny else 'x is at least 0')
            compare(base, restricted, 1, 'stronger precondition')
            compare(restricted, base, 0, 'preserved')
            # Narrowing the only guard loses arithmetic safety even if the
            # predicate imposes no constraint on the mathematical result.
            tautology = 'r == r' if ny else 'r equals r'
            total = revision('total', tautology)
            guarded = revision('guarded', tautology, guard='x >= 0' if ny else 'x is at least 0')
            compare(total, guarded, 1, 'weaker safety coverage')
            compare(guarded, total, 0, 'preserved')
            removed, empty = capture(plain)
            assert empty['subjects'] == []
            compare(base, removed, 1, 'removed')
            compare(removed, base, 0, 'added')
            run([*PROOF, 'replay', *common, *solver, removed, plain], 1, 'no obligations')
            # A whitespace edit alone changes source identity while preserving
            # the contract. Exact replay and logical comparison differ here.
            copy.write_bytes(b'\n' + copy.read_bytes())
            run([*PROOF, 'replay', *common, *solver, base, copy], 1, 'does not match')
            shifted = write('shifted.json', run([*PROOF, 'record', *common, copy]))
            diff = json.loads(run([*PROOF, 'compare', '--json', *solver, base, shifted]))
            assert diff['sources_changed'] and not diff['obligations_changed'] and diff['preserved'], diff

        if args.unavailable:
            print('Proof records require a proof-enabled compiler on both language surfaces.')
            return

        if solver:
            compare(profiles['ny'], profiles['matrix'], 0, 'preserved')
            base = profiles['ny']
            source = work / 'base.ny'
            run([*PROOF, 'replay', *common, '--solver', work / 'missing-solver', base, source], 2)
            if os.name == 'posix':
                unknown = write('unknown-solver', '#!/bin/sh\ncat >/dev/null\necho unknown\n')
                unknown.chmod(0o700)
                run([*PROOF, 'replay', *common, '--solver', unknown, base, source], 2, 'inconclusive')
            original = json.loads(base.read_text(encoding='utf-8'))
            altered = json.loads(base.read_text(encoding='utf-8'))
            altered['subjects'][0]['queries'][0]['line'] += 1
            changed = write('changed.json', json.dumps(altered))
            run([*PROOF, 'replay', *common, *solver, changed, source], 1, 'does not match')
            # JSON booleans compare equal to 0 and 1 in Python. Neither may
            # stand in for a node index. Cycles and unknown ops also fail.
            for bad in ({'op': 'and', 'value': '', 'args': [0, 0]},
                        {'op': 'unknown', 'value': '', 'args': []}):
                altered = json.loads(base.read_text(encoding='utf-8'))
                altered['subjects'][0]['nodes'][0] = bad
                compare(base, write('invalid.json', json.dumps(altered)), 2, 'invalid proof record')
            original['subjects'][0]['queries'][0]['root'] = True
            invalid = write('boolean.json', json.dumps(original))
            run([*PROOF, 'replay', *common, *solver, invalid, source], 2, 'invalid proof record')

        # An opt-in budget failure must withhold the entire snapshot, even
        # after earlier checks succeeded. Ordinary analysis has no such cap.
        many = write('many.ny', '''fn positive(x: i64) -> i64
    where (x > 0)
    return x
end fn
fn main() -> i32
''' + '    println(positive(1))\n' * 256 + '    return 0\nend fn\n')
        over = json.loads(run([*analyze, '--proof-record', many], 1, '256 subjects'))
        assert not over['success'] and 'proof_record' not in over
        assert json.loads(run([*analyze, many]))['success']

        # A call with a closed argument gets its own obligation. Replacing
        # an imported source with its binary library must keep the proof.
        library = work / 'library'
        library.mkdir()
        provider = write('library/helper.matrix', '''book helper
public bounded receives x as number returns number
    requires x is at least 0
begin paragraph
    give x
end paragraph
''')
        consumer = write('consumer.ny', '''import helper
fn main() -> i32
    println(helper::bounded(7))
    return 0
end fn
''')
        for form in ('source', 'binary'):
            if form == 'binary':
                binary = library / 'helper.nil'
                run([compiler, '--quiet', '--no-stdlib', '--no-bundle', '--emit-library',
                     '--emit-binary-nil', '-o', binary, provider])
                provider.unlink()
            artifact, info = capture(consumer, '-I', library)
            assert digest(provider if form == 'source' else binary) in info['dependencies']
            target, = [s for s in info['subjects'] if s['kind'] == 'function']
            call, = [s for s in info['subjects'] if s['kind'] == 'call']
            assert target['name'] == 'helper::bounded' and call['source'] == digest(consumer)
            assert any(q['kind'] == 'call' for q in call['queries'])
            if form == 'source':
                provider.write_bytes(provider.read_bytes() + b'\n')
                if solver:
                    run([*PROOF, 'replay', *common, *solver, '-I', library, artifact, consumer], 1, 'does not match')
        print('Ny and Matrix proof records passed' + (', including cvc5 replay and comparison.' if solver else '.'))


if __name__ == '__main__':
    main()
