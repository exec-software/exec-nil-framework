#!/usr/bin/env python3
"""Check Ny/Matrix feature policy through project builds, cache and test runners."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from feature_options import ALL_OFF, FEATURES, ROOT
from incremental_build_contract import windows_launcher

ALL_ON = ['--' + name for name in FEATURES]


def checking_compiler(work, compiler, cxx):
    """Require the same ordered options on every real compiler invocation."""
    script = work / 'checking compiler'
    script.write_text('#!' + sys.executable + '\n' + f'''
import json, os, subprocess, sys
flags = [a for a in sys.argv[1:] if a in {ALL_OFF + ALL_ON!r}]
expected = json.loads(os.environ['EXPECTED_FEATURE_OPTIONS'])
if flags != expected:
    sys.exit(f'compiler received {{flags}} instead of {{expected}}: {{sys.argv}}')
sys.exit(subprocess.call([{str(compiler)!r}, *sys.argv[1:]]))
''', encoding='utf-8', newline='\n')
    if os.name == 'nt':
        launcher = script.with_suffix('.exe')
        windows_launcher(cxx, launcher, script, work)
        return launcher
    script.chmod(0o755)
    return script


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for tool in ('builder', 'tester', 'compiler', 'interpreter'):
        parser.add_argument('--' + tool, type=Path, required=True)
    parser.add_argument('--llvm', default='OFF')
    parser.add_argument('--cxx', type=Path)
    args = parser.parse_args()
    if os.name == 'nt' and not args.cxx:
        parser.error('--cxx is required on Windows for the compiler launcher')
    builder, tester, compiler, interpreter = [
        path.resolve(strict=True) for path in (args.builder, args.tester, args.compiler, args.interpreter)]
    native = args.llvm.upper() in ('ON', 'TRUE', 'YES', '1')
    target = 'all' if native else 'vm'
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    with tempfile.TemporaryDirectory(prefix='nil project features ') as directory:
        work = Path(directory).resolve()
        checked = checking_compiler(work, compiler, args.cxx)

        def run(*command, flags=(), status=0):
            # Darwin can spend several minutes fingerprinting the native toolchain.
            timeout = 300 if sys.platform == 'darwin' and 'all' in command else 180
            result = subprocess.run([*command, *flags], cwd=work, text=True, capture_output=True,
                                    stdin=subprocess.DEVNULL, timeout=timeout,
                                    env=dict(env, EXPECTED_FEATURE_OPTIONS=json.dumps(flags)))
            assert result.returncode == status, (command, flags, result.returncode,
                                                 result.stderr[:1500], result.stdout[:1000])
            return result

        for tool, command in [(builder, 'check'), (tester, 'list')]:
            help_text = run(tool, '--help').stdout
            assert all(flag in help_text for flag in ALL_ON + ALL_OFF)
            for unknown in ('--no-typecheck', '--proof-record', '--no-proof'):
                failure = run(tool, command, unknown, status=2)
                assert 'unknown option: ' + unknown in failure.stderr
        for command in ('init', 'convert', 'describe', 'fetch'):
            failure = run(builder, command, '--no-proofs', status=2)
            assert '--no-proofs requires check, build, run or test' in failure.stderr

        project = work / 'nil.project.json'
        tools = ['--compiler', checked, '--interpreter', interpreter]
        tests = [*tools, '--tester', tester, '--format', 'json']
        # Set every feature both ways, including repeated and conflicting flags.
        enabled = [*ALL_ON, *ALL_OFF, '--associated-types', '--trait-defaults', '--trait-defaults']
        for language in ('ny', 'matrix'):
            entry = work / ('iterator.' + language)
            test = ('\ntest "works"\n    assert.true(yes)\nend test\n' if language == 'ny' else
                    '\nworks begin test\n    expect yes\nend test\n')
            entry.write_text((ROOT / 'examples/traits' / entry.name).read_text(encoding='utf-8') + test,
                             encoding='utf-8')
            manifest = {'schema': 'nil.project.v1', 'name': 'iterator', 'entry': entry.name}
            project.write_text(json.dumps(manifest), encoding='utf-8')
            report = run(builder, 'check', *tools, '--format', 'json',
                         flags=['--associated-types', '--no-associated-types'], status=1)
            diagnostics = json.loads(report.stdout)['diagnostics']
            assert any('--no-associated-types' in d['message'] for d in diagnostics)
            for command in ([tester, 'list', *tools, '--format', 'json', entry],
                            [builder, 'test', *tests]):
                result = run(*command, flags=['--no-trait-defaults'], status=2)
                errors = json.loads(result.stdout)['errors']
                assert any('discovery failed' in e and '--no-trait-defaults' in e for e in errors)

            run(builder, 'build', *tools, '--target', target, flags=enabled)
            result = run(builder, 'test', *tests, '--target', target, flags=enabled)
            report = json.loads(result.stdout)
            assert report['summary']['passed'] == (2 if native else 1), report
            assert not report['errors']
            blocked = run(builder, 'run', *tools, flags=['--no-trait-defaults'], status=1)
            assert '--no-trait-defaults' in blocked.stderr and '1125' not in blocked.stdout
            # After -- the identical spelling is a program argument.
            output = run(builder, 'run', *tools, '--', '--no-trait-defaults')
            assert output.stdout.splitlines() == ['125', '625', '1125'], output

        # Cache identity follows effective settings, not the flag sequence.
        same = run(builder, 'build', *tools, flags=[*ALL_OFF, *ALL_ON])
        assert 'up to date:' in same.stderr, same
        changed = run(builder, 'build', *tools, flags=['--no-proofs'])
        assert 'building iterator (vm bundle)' in changed.stderr, changed
        same = run(builder, 'build', *tools, flags=['--no-proofs', '--proofs', '--no-proofs'])
        assert 'up to date:' in same.stderr, same

        changed = run(builder, 'build', *tools, flags=['--no-proofs', '--no-refinements'])
        assert 'building iterator (vm bundle)' in changed.stderr, changed
        same = run(builder, 'build', *tools, flags=['--no-proofs', '--refinements', '--no-refinements'])
        assert 'up to date:' in same.stderr, same

        # Reject a proof in a referenced project even if the root has no contracts.
        dependency = work / 'dependency.json'
        dependency.write_text(json.dumps({'schema': 'nil.project.v1', 'name': 'reservations',
                                          'entry': str(ROOT / 'examples/proofs/reservations.ny')}),
                              encoding='utf-8')
        manifest['projectReferences'] = [dependency.name]
        project.write_text(json.dumps(manifest), encoding='utf-8')
        blocked = run(builder, 'build', *tools, flags=['--no-proofs'], status=1)
        assert '--no-proofs' in blocked.stderr and 'reservations.ny' in blocked.stderr, blocked
        # An enabled build must not mask a later refusal of the same source.
        ranged = work / 'bounded.ny'
        ranged.write_text("""@range(0, 4096)
struct ObjectLength
    amount: i64
end struct
fn main() -> i32
    let item = ObjectLength(4096)
    println(item.amount)
    return 0
end fn
test "literal"
    let item = ObjectLength(0)
    assert.true(item.amount == 0)
end test
""", encoding='utf-8')
        project.write_text(json.dumps({'schema': 'nil.project.v1', 'name': 'bounded',
                                       'entry': ranged.name}), encoding='utf-8')
        run(builder, 'build', *tools)
        blocked = run(builder, 'build', *tools, flags=['--no-refinements'], status=1)
        assert '--no-refinements' in blocked.stderr and 'bounded.ny' in blocked.stderr, blocked
        blocked = run(builder, 'test', *tests, flags=['--no-refinements'], status=2)
        assert '--no-refinements' in str(json.loads(blocked.stdout)['errors']), blocked
        assert run(builder, 'run', *tools).stdout.splitlines() == ['4096']
    print('Ny and Matrix project and test feature options agree with nilcompiler.')


if __name__ == '__main__':
    main()
