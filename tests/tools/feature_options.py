#!/usr/bin/env python3
"""Feature settings must agree across compilation, analysis and diagnostic recovery."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]
FEATURES = ('branch-ownership', 'pattern-loops', 'proofs', 'effects', 'refinements', 'associated-types', 'trait-defaults')
ALL_OFF = ['--no-' + name for name in FEATURES]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--unavailable', action='store_true')
    parser.add_argument('--native', action='store_true')
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    with tempfile.TemporaryDirectory(prefix='nil-features-') as temp:
        work = Path(temp).resolve()
        output = work / 'program.nil'

        def run(*flags, status=0):
            cp = subprocess.run([compiler, *flags], cwd=work, env=env, capture_output=True,
                                text=True, stdin=subprocess.DEVNULL, timeout=30)
            if cp.returncode != status:
                raise AssertionError((flags, status, cp.returncode, cp.stderr, cp.stdout[:500]))
            return cp

        help_text = run('--help').stdout
        for feature in FEATURES:
            assert '--' + feature in help_text and '--no-' + feature in help_text

        for language in ('ny', 'matrix'):
            # Disabling pattern loops must leave ordinary loops and matches available.
            ordinary = work / ('ordinary.' + language)
            ordinary.write_text(
                'fn main() -> i32\nloop\nmatch 1\n_ -> break\nend match\nend loop\nreturn 0\nend fn\n'
                if language == 'ny' else
                'book ordinary\nmain returns override integer begin paragraph\nrepeat forever\n'
                'consider 1\notherwise stop repeating\nend consider\nend repeat\ngive 0\nend paragraph\n',
                encoding='utf-8')
            run('--no-stdlib', *ALL_OFF, '--quiet', '--no-bundle', '-o', output, ordinary)
            assert output.stat().st_size > 0
            assert json.loads(run('--analyze', '--no-stdlib', *ALL_OFF, ordinary).stdout)['success']
            conflict = run('--analyze', '--proof-record', '--no-proofs', ordinary, status=2)
            assert '--proof-record cannot be combined with --no-proofs' in conflict.stderr
            for feature, source, includes in (
                ('refinements', ROOT / f'examples/refinements/object-length.{language}', ['-I', ROOT / 'nilstd/src']),
                ('effects', ROOT / f'examples/effects/shipping.{language}', ['--no-stdlib']),
                ('proofs', ROOT / f'examples/proofs/reservations.{language}', ['--no-stdlib']),
                ('pattern-loops', ROOT / f'tests/language/pattern-loop.{language}', ['-I', ROOT / 'nilstd/src']),
            ):
                off = '--no-' + feature
                on = '--' + feature
                disabled = [*includes, on, *ALL_OFF]
                report = json.loads(run('--analyze', *disabled, source, status=1).stdout)
                assert not report['success'] and any(
                    d['severity'] == 'error' and off in d['message'] and d['start'] is not None
                    for d in report['diagnostics']), (source, report['diagnostics'])
                if feature == 'proofs':
                    claims = report['reflection']['properties']
                    assert claims and not any(c['verified'] for c in claims)
                if feature == 'effects':
                    effects = report['reflection']['effects']
                    assert [e['limit'] for e in effects] == ['none', 'output']
                    assert not any(e['verified'] for e in effects)
                # None of the output modes may replace a previously valid artifact.
                routes = [['--no-bundle'], ['--emit-library', '--emit-binary-nil', '--no-bundle'], []]
                if args.native:
                    routes.append(['--native'])
                for route in routes:
                    for recovery in ([], ['--no-typecheck']):
                        target = work / ('existing.nil' if route and route[0] != '--native'
                                         else 'existing.exe' if os.name == 'nt' else 'existing')
                        target.write_bytes(b'prior artifact')
                        cp = run(*disabled, *route, *recovery, '--quiet', '-o', target, source, status=1)
                        assert off in cp.stderr and target.read_bytes() == b'prior artifact', (route, cp)
                # Re-enable just this feature. A CLI flag cannot supply a missing solver.
                restored = [*disabled, on]
                if feature == 'proofs' and args.unavailable:
                    cp = run('--analyze', *restored, source, status=1)
                    assert 'unavailable' in cp.stdout and off not in cp.stdout
                    continue
                record = ['--proof-record'] if feature == 'proofs' else []
                report = json.loads(run('--analyze', *record, *restored, source).stdout)
                assert report['success']
                if feature == 'effects':
                    reflected = report['reflection']
                    effects = reflected['effects']
                    assert [e['limit'] for e in effects] == ['none', 'output']
                    assert all(e['verified'] for e in effects)
                    for e in effects:
                        assert any(a['name'] == 'effects' and a['owner_id'] == e['owner_id']
                                   and a['line'] == e['line'] and a['arguments'] == e['limit']
                                   for a in reflected['annotations'])
                if record:
                    assert report['proof_record'] and all(
                        c['verified'] for c in report['reflection']['properties'])
                run(*restored, '--quiet', '--no-bundle', '-o', output, source)

        # Rechecking a library interface must honor the importing build's
        # flags, even if the library itself was built with every feature on.
        provider = work / 'helper.ny'
        provider.write_text("""module helper
@range(0, 4096)
pub struct ObjectLength
    amount: i64
end struct
enum Status
Idle
end enum
pub trait Input
    type Item
    fn read(self) -> Item
    fn peek(self) -> Item
        return self.read()
    end fn
end trait
@effects(none)
pub fn square(x: i64) -> i64
    return x * x
end fn
pub fn inspect(flag: bool) -> i32
    let state: Status = Status.Idle
    while let Status.Idle = state
        break
    end while
    let buffer = owned<i32>(1)
    if flag then
        let moved = owned_move(buffer)
        return *moved
    end if
    return *buffer
end fn
""" + ("" if args.unavailable else """@effects(none)
pub fn identity(x: i64) -> i64
    assert property(answer, answer == x)
    return x
end fn
"""), encoding='utf-8', newline='\n')
        caller = work / 'caller.matrix'
        caller.write_text("""book caller
read helper
main returns override integer begin paragraph
    give helper::inspect with no
end paragraph
""", encoding='utf-8', newline='\n')
        binary = work / 'helper.nil'
        for dependency in (provider, binary):
            if dependency == binary:
                run('--no-stdlib', '--quiet', '--no-bundle', '--emit-library',
                    '--emit-binary-nil', '-o', binary, provider)
                provider.unlink()
            base = ['--no-stdlib', '-I', work]
            run('--analyze', *base, caller)
            for option in ALL_OFF:
                if args.unavailable and option == '--no-proofs':
                    continue
                cp = run('--analyze', *base, option, caller, status=1)
                errors = [d for d in json.loads(cp.stdout)['diagnostics'] if d['severity'] == 'error']
                expected = 'use after move' if option == '--no-branch-ownership' else option
                matches = [d for d in errors if expected in d['message']]
                assert matches, (dependency, option, errors)
                for diagnostic in matches:
                    if dependency == provider:
                        assert Path(diagnostic['path']) == provider and diagnostic['start'] is not None
                    else:
                        # An embedded source interface has no editor-openable path.
                        assert diagnostic['path'] is None and diagnostic['start'] is None
    print('Ny and Matrix feature switches agree in compilation and analysis.')


if __name__ == '__main__':
    main()
