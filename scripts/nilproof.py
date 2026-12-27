#!/usr/bin/env python3
"""Record checked NIL contracts, replay their conditions with cvc5 or compare revisions."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import sys


MAX_BYTES = 8 * 1024 * 1024
DIGEST = re.compile(r'[0-9a-f]{64}')
CONTRACT = ('types', 'requires', 'ensures', 'coverage')
SAT = ('requirement', 'guard')
UNSAT = ('safety', 'property', 'definedness', 'loop-entry', 'loop-step', 'call')
INT, BOOL, ARRAY = 'Int', 'Bool', '(Array Int Int)'
SCALARS = ('i32', 'i64', 'bool')
SYMBOLS = {'var': INT, 'flag': BOOL, 'array': ARRAY}


def require(ok, message):
    if not ok:
        raise ValueError(f'invalid proof record: {message}')


def shape(obj, fields):
    require(isinstance(obj, dict) and obj.keys() == set(fields), 'unexpected or missing fields')


def index(i, bound=1 << 31):
    # JSON booleans must never compare equal to numeric IDs.
    return type(i) is int and 0 <= i < bound


def unique(items):
    obj = dict(items)
    require(len(obj) == len(items), 'duplicate JSON key')
    return obj


def decode(data):
    require(len(data) <= MAX_BYTES, 'input exceeds 8 MiB')
    try:
        return json.loads(data.decode('utf-8'), object_pairs_hook=unique)
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as error:
        raise ValueError('invalid proof record: malformed UTF-8 JSON') from error


def read(path):
    with path.open('rb') as stream:
        return decode(stream.read(MAX_BYTES + 1))


def analyze(args):
    cmd = [args.compiler, '--analyze', '--proof-record']
    if args.no_stdlib:
        cmd.append('--no-stdlib')
    for directory in args.includes:
        cmd.extend(['-I', directory.absolute()])
    cmd.append(args.source.absolute())
    run = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    if run.returncode and not run.stdout:
        raise ValueError('analysis failed: ' + run.stderr[:1024].decode('utf-8', 'replace').strip())
    report = decode(run.stdout)
    if not isinstance(report, dict) or report.get('schema') != 'nil.analysis.v1':
        raise ValueError('analysis failed: invalid compiler output')
    if run.returncode or report.get('success') is not True:
        messages = [str(d.get('message', '')) for d in (report.get('diagnostics') or [])
                    if isinstance(d, dict) and d.get('severity') == 'error']
        raise ValueError('analysis failed: ' + ' '.join(messages)[:1024])
    reflection = report.get('reflection')
    if (not isinstance(reflection, dict) or reflection.get('semantic_checked') is not True
            or reflection.get('truncated') is not False or report.get('dependenciesComplete') is not True
            or 'proof_record' not in report):
        raise ValueError('analysis failed: incomplete proof evidence')
    return report['proof_record']


@dataclass(frozen=True)
class Subject:
    name: str
    signature: tuple
    queries: tuple
    contract: tuple


def sort_of(op, value, sorts):
    """Check every term before any portion of a record reaches the solver."""
    if not sorts:
        if op == 'int' and re.fullmatch(r'0|[1-9][0-9]{0,19}', value):
            return INT
        if op == 'bool' and value in ('true', 'false'):
            return BOOL
        if op in SYMBOLS:
            return SYMBOLS[op]
    require(not value, 'unexpected value on an operator')
    if op in ('=', 'distinct') and len(sorts) == 2 and sorts[0] == sorts[1]:
        return BOOL
    if op == 'ite' and len(sorts) == 3 and sorts[0] == BOOL and sorts[1] == sorts[2]:
        return sorts[1]
    if op == 'select' and sorts == [ARRAY, INT]:
        return INT
    if (op == 'not' and sorts == [BOOL]) or (op == '=>' and sorts == [BOOL, BOOL]):
        return BOOL
    if op in ('and', 'or') and len(sorts) >= 2 and all(s == BOOL for s in sorts):
        return BOOL
    if op in ('<', '<=', '>', '>=') and sorts == [INT, INT]:
        return BOOL
    if (op in ('div', 'mod', '-') and sorts == [INT, INT]) or (op == '-' and sorts == [INT]):
        return INT
    if op in ('+', '*') and len(sorts) >= 2 and all(s == INT for s in sorts):
        return INT
    raise ValueError('invalid proof record: unknown operator, wrong arity or incompatible sorts')


class Terms:
    """Intern equal terms across versions so formal parameters share one symbol."""

    def __init__(self):
        self.ids = {}
        self.terms = []
        self.sorts = []

    def add(self, op, value, args):
        key = op, value, tuple(args)
        if key not in self.ids:
            self.sorts.append(sort_of(op, value, [self.sorts[i] for i in args]))
            self.ids[key] = len(self.terms)
            self.terms.append(key)
        return self.ids[key]

    def solve(self, solver, roots):
        if not roots:
            return []
        # Include only reachable terms, once each. No record-provided identifier
        # or free-form SMT text is ever copied to the solver's command stream.
        needed = set(roots)
        for i in reversed(range(len(self.terms))):
            if i in needed:
                needed.update(self.terms[i][2])
        script = ['(set-logic ALL)']
        for i in sorted(needed):
            op, value, args = self.terms[i]
            if op in SYMBOLS:
                script.append(f'(declare-const n{i} {self.sorts[i]})')
            else:
                expr = value if not args else '(' + op + ''.join(f' n{arg}' for arg in args) + ')'
                script.append(f'(define-fun n{i} () {self.sorts[i]} {expr})')
        for root in roots:
            script.extend(['(push 1)', f'(assert n{root})', '(check-sat)', '(pop 1)'])
        run = subprocess.run([solver, '--lang=smt2', '--incremental', '--tlimit-per=5000'],
                             input=('\n'.join(script) + '\n').encode('ascii'),
                             capture_output=True, timeout=60)
        results = run.stdout.decode('utf-8').splitlines()
        if run.returncode or len(results) != len(roots):
            detail = (run.stderr or run.stdout)[:512].decode('utf-8', 'replace').strip()
            raise ValueError(f'inconclusive solver results, expected {len(roots)} answers: {detail}')
        for position, result in enumerate(results, start=1):
            if result not in ('sat', 'unsat'):
                raise ValueError(f'inconclusive solver result for query {position}: {result[:256]}')
        return results

    def counterexample(self, assumptions, claim):
        negated = self.add('not', '', [claim])
        return self.add('and', '', [*assumptions, negated])


def symbols(parameters, result):
    names = {'result': 'flag' if result == 'bool' else 'var'}
    arrays = 0
    for i, typ in enumerate(parameters):
        if typ == 'array<i64>':
            names[f'arg{i}_length'] = 'var'
            names[f'array{arrays}'] = 'array'
            arrays += 1
        else:
            names[f'arg{i}'] = 'flag' if typ == 'bool' else 'var'
    return names


def subject(data, terms):
    function = isinstance(data, dict) and data.get('kind') == 'function'
    shape(data, ('kind', 'source', 'line', 'name', 'parameters', 'result', 'nodes', 'queries')
          + (CONTRACT if function else ()))
    name = data['name']
    require((function or data['kind'] == 'call') and isinstance(name, str) and name
            and name.isprintable() and index(data['line']), 'invalid subject')
    parameters, result = data['parameters'], data['result']
    require(isinstance(parameters, list) and len(parameters) <= 64 and result in SCALARS
            and all(t in SCALARS + ('array<i64>',) for t in parameters), 'invalid signature')
    formal = symbols(parameters, result)
    ids, local, output = [], [], []
    for node in data['nodes']:
        shape(node, ('op', 'value', 'args'))
        op, value, refs = node['op'], node['value'], node['args']
        require(isinstance(op, str) and isinstance(value, str) and isinstance(refs, list)
                and all(index(i, len(ids)) for i in refs), 'invalid or forward node reference')
        if op in SYMBOLS:
            require(formal.get(value) == op or
                    (op == 'var' and re.fullmatch(r'head(0|[1-9][0-9]{0,9})', value)) or
                    (op == 'array' and re.fullmatch(r'array(0|[1-9][0-9]{0,9})', value)),
                    'invalid symbol')
        local.append((op in SYMBOLS and value not in formal) or any(local[i] for i in refs))
        output.append((op in SYMBOLS and value == 'result') or any(output[i] for i in refs))
        ids.append(terms.add(op, value, [ids[i] for i in refs]))

    def root(i):
        require(index(i, len(ids)) and terms.sorts[ids[i]] == BOOL, 'invalid boolean root')
        return ids[i]

    contract = ()
    if function:
        contract = tuple(root(data[key]) for key in CONTRACT)
        require(not any(local[data[k]] for k in CONTRACT)
                and not any(output[data[k]] for k in ('requires', 'coverage')),
                'contract refers to implementation state')
    queries = []
    for query in data['queries']:
        shape(query, ('kind', 'expected', 'root', 'line'))
        kind, expected = query['kind'], query['expected']
        require(index(query['line']) and (kind in SAT and expected == 'sat'
                or kind in UNSAT and expected == 'unsat'), 'invalid query kind or expected result')
        queries.append((kind, expected, query['line'], root(query['root'])))
    require(queries, 'subject has no queries')
    return Subject(name, (tuple(parameters), result), tuple(queries), contract)


def validate(record, terms):
    shape(record, ('schema', 'solver', 'solver_version', 'language', 'entry', 'dependencies', 'subjects'))
    require(record['schema'] == 'nil.proof.v1' and record['solver'] == 'Z3'
            and record['language'] in ('ny', 'matrix'), 'unknown schema, solver or language')
    deps, items = record['dependencies'], record['subjects']
    require(isinstance(deps, list) and all(isinstance(d, str) and DIGEST.fullmatch(d) for d in deps)
            and deps == sorted(deps) and record['entry'] in deps, 'invalid source identities')
    require(isinstance(items, list) and len(items) <= 256, 'invalid subject list')
    version = record['solver_version']
    require(isinstance(version, str) and (re.fullmatch(r'[0-9]+(?:\.[0-9]+){3}', version)
            if items else version == 'unused'), 'invalid solver version')
    sources = set(deps)
    subjects = []
    signatures = {}
    nodes = edges = queries = 0
    for item in items:
        require(isinstance(item, dict) and isinstance(item.get('source'), str) and item['source'] in sources
                and isinstance(item.get('nodes'), list) and isinstance(item.get('queries'), list),
                'invalid subject source or graph')
        nodes += len(item['nodes'])
        queries += len(item['queries'])
        edges += sum(len(n['args']) for n in item['nodes']
                     if isinstance(n, dict) and isinstance(n.get('args'), list))
        require(nodes <= 65536 and queries <= 4096 and edges <= 262144, 'graph limit exceeded')
        checked = subject(item, terms)
        if checked.contract:
            require(checked.name not in signatures, 'duplicate function subject')
            signatures[checked.name] = checked.signature
        subjects.append(checked)
    for checked in subjects:
        if not checked.contract:
            require(signatures.get(checked.name) == checked.signature and checked.queries[-1][0] == 'call',
                    'closed call without a matching function or call obligation')
    return subjects


def replay(args):
    baseline = read(args.record)
    validate(baseline, Terms())
    current = analyze(args)
    terms = Terms()
    checked = validate(current, terms)
    if current != baseline:
        print('record does not match current analysis', file=sys.stderr)
        return 1
    # Only the freshly regenerated conditions go to the independent solver.
    tasks = [(s.name, *q) for s in checked for q in s.queries]
    if not tasks:
        print('no obligations to replay', file=sys.stderr)
        return 1
    results = terms.solve(args.solver, [t[-1] for t in tasks])
    for (name, kind, expected, line, _), actual in zip(tasks, results):
        if actual != expected:
            print(f'replay failed for {name} at line {line} ({kind}), expected {expected}, got {actual}',
                  file=sys.stderr)
            return 1
    obligations = 'obligation' if len(tasks) == 1 else 'obligations'
    subjects = 'subject' if len(checked) == 1 else 'subjects'
    print(f'replayed {len(tasks)} {obligations} across {len(checked)} {subjects}')
    return 0


def obligations(subjects):
    # Both versions use the same interned terms. Exclude source locations so
    # a comment or declaration move alone leaves the obligations unchanged.
    return sorted((s.name, s.signature, s.contract,
                   tuple((kind, expected, root) for kind, expected, _, root in s.queries))
                  for s in subjects)


def compare(args):
    terms = Terms()
    before, after = read(args.before), read(args.after)
    old, new = validate(before, terms), validate(after, terms)
    previous = {s.name: s for s in old if s.contract}
    current = {s.name: s for s in new if s.contract}
    changes = {}
    tasks = []
    failed = False
    for name in sorted(previous.keys() | current.keys()):
        changes[name] = []
        if name not in previous:
            changes[name].append('added')
        elif name not in current:
            changes[name].append('removed')
            failed = True
        elif previous[name].signature != current[name].signature:
            changes[name].append('incompatible signature')
            failed = True
        else:
            old_types, old_pre, old_post, old_safe = previous[name].contract
            new_types, new_pre, new_post, new_safe = current[name].contract
            common = [old_types, new_types, old_pre]
            if old_pre != new_pre:
                tasks.append((name, 'stronger precondition', terms.counterexample(common, new_pre)))
            if old_safe != new_safe:
                tasks.append((name, 'weaker safety coverage',
                              terms.counterexample([*common, old_safe], new_safe)))
            # Keep the return value free. Substituting the implementation here
            # would hide a weakened guarantee whenever the old body still works.
            if old_post != new_post:
                tasks.append((name, 'weaker guarantee',
                              terms.counterexample([*common, new_pre, new_post], old_post)))
    results = terms.solve(args.solver, [root for _, _, root in tasks])
    for (name, reason, _), answer in zip(tasks, results):
        if answer == 'sat':
            failed = True
            changes[name].append(reason)
    sources_changed = any(before[k] != after[k] for k in ('entry', 'dependencies', 'language'))
    obligations_changed = obligations(old) != obligations(new)
    functions = [{'name': name, 'findings': reasons or ['preserved']}
                 for name, reasons in changes.items()]
    if args.json:
        report = {'schema': 'nil.proof.diff.v1', 'preserved': not failed,
                  'sources_changed': sources_changed, 'obligations_changed': obligations_changed,
                  'functions': functions}
        print(json.dumps(report, sort_keys=True, separators=(',', ':')))
    else:
        print('sources', 'changed' if sources_changed else 'unchanged')
        print('obligations', 'changed' if obligations_changed else 'unchanged')
        for function in functions:
            print(function['name'], ', '.join(function['findings']))
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest='command', required=True)
    record = commands.add_parser('record', help='write one checked proof record to stdout')
    check = commands.add_parser('replay', help='verify a record against source, then check every query')
    diff = commands.add_parser('compare', help='check whether new contracts preserve old guarantees')
    for command in (record, check):
        command.add_argument('--compiler', default='nilcompiler', help='proof-enabled nilcompiler executable')
        command.add_argument('--no-stdlib', action='store_true')
        command.add_argument('-I', dest='includes', action='append', type=Path, default=[], metavar='DIR')
    for command in (check, diff):
        command.add_argument('--solver', default='cvc5', help='cvc5 executable')
    record.add_argument('source', type=Path)
    check.add_argument('record', type=Path)
    check.add_argument('source', type=Path)
    diff.add_argument('--json', action='store_true', help='emit a nil.proof.diff.v1 review report')
    diff.add_argument('before', type=Path)
    diff.add_argument('after', type=Path)
    args = parser.parse_args()
    if args.command == 'compare':
        return compare(args)
    if args.command == 'replay':
        return replay(args)
    data = analyze(args)
    validate(data, Terms())
    text = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    output = (text + '\n').encode('utf-8')
    require(len(output) <= MAX_BYTES, 'record exceeds 8 MiB')
    sys.stdout.buffer.write(output)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.TimeoutExpired, RecursionError) as error:
        print(f'nilproof: {error}', file=sys.stderr)
        sys.exit(2)
