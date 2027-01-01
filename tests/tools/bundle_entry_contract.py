#!/usr/bin/env python3
"""Ensure an application bundle contains a usable entry before publication."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for tool in ('compiler', 'interpreter', 'builder'):
        parser.add_argument('--' + tool, type=Path, required=True)
    args = parser.parse_args()
    cc, vm, builder = (tool.resolve(strict=True) for tool in
                       (args.compiler, args.interpreter, args.builder))
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('NY_', 'NIL_'))}
    checks = 0
    with tempfile.TemporaryDirectory(prefix='nil bundle entry ') as tmp:
        work = Path(tmp).resolve(strict=True)
        suffix = '.exe' if os.name == 'nt' else ''
        app = work / ('program' + suffix)
        artifact = work / 'page.nil'
        sentinel = b'previous output\n'

        def run(*command, status=0):
            nonlocal checks
            result = subprocess.run(list(map(str, command)), cwd=work, env=env, text=True,
                                    capture_output=True, stdin=subprocess.DEVNULL, timeout=45)
            assert result.returncode == status, (command, result.returncode,
                                                 result.stderr[:1200], result.stdout[:500])
            checks += 1
            return result

        def reject(message, *inputs):
            app.write_bytes(sentinel)
            for flags in ([], ['--bundle', '--emit-binary-nil', '--bundle-strict-bounds']):
                result = run(cc, '--quiet', '--no-stdlib', '--interpreter', vm,
                             *flags, '-o', app, *inputs, status=1)
                assert message in result.stderr and app.read_bytes() == sentinel, result
                assert not list(work.glob('.ny-bundle-*'))

        missing = "no 'main' entry point"
        sources = {}
        for language in ('ny', 'matrix'):
            started = time.monotonic()
            print(f"Checking {language} bundle entries after {checks} invocations", flush=True)
            ny = language == 'ny'
            src = work / ('page.' + language)
            sources[language] = src
            library = ('module quantities\npub fn sum_units() -> i64\n return 42\nend fn\n' if ny
                       else 'book quantities\nsum-units returns number begin paragraph\n give 42\nend paragraph\n')
            src.write_text(library, encoding='utf-8')
            reject(missing, src)
            assert json.loads(run(cc, '--analyze', src).stdout)['success']
            for flags in ([], ['--emit-binary-nil'], ['--emit-binary-nil', '--emit-library']):
                artifact.write_bytes(b'')
                run(cc, '--quiet', '--no-bundle', *flags, '-o', artifact, src)
                assert artifact.stat().st_size > 0
                if '--emit-library' not in flags:
                    assert missing in run(vm, '--no-ai', artifact, status=1).stderr

            # Test discovery and harness generation remain valid on library pages.
            test = ('test "sample"\n println("case")\nend test\n' if ny
                    else 'sample begin test\n say "case"\nend test\n')
            src.write_text(library + test, encoding='utf-8')
            cases = json.loads(run(cc, '--test-list', src).stdout)['tests']
            assert len(cases) == 1
            run(cc, '--quiet', '--test', '--interpreter', vm, '-o', app, src)
            assert run(app, cases[0]['id'], status=77).stdout == 'case\n'

            src.write_text('fn main(item: i32) -> i32\n return item\nend fn\n' if ny else
                           'book quantities\nmain receives item as number returns number begin paragraph\n'
                           ' give item\nend paragraph\n', encoding='utf-8')
            reject("entry function 'main' must declare 0 parameters", '--no-typecheck', src)

            valid = ('module start\nfn main()\n println("entry")\nend fn\n' if ny else
                     'book quantities\nmain returns override integer begin paragraph\n'
                     ' say "entry"\n give 0\nend paragraph\n')
            src.write_text(valid, encoding='utf-8')
            for flags in ([], ['--emit-binary-nil', '--debug-info']):
                run(cc, '--quiet', '--interpreter', vm, *flags, '-o', app, src)
                assert run(app).stdout == 'entry\n'

            # A failed replacement must keep the last executable and its cache key.
            print(f"Checking {language} project publication after {checks} invocations", flush=True)
            name = 'client' + language
            (work / 'nil.project.json').write_text(json.dumps({
                'schema': 'nil.project.v1', 'name': name, 'entry': src.name,
                'outputDirectory': 'build'}), encoding='utf-8')
            command = [builder, 'build', '--compiler', cc, '--interpreter', vm]
            target = work / 'build' / (name + suffix)
            state = target.parent / '.nilbuild' / (target.name + '.nildata')
            src.write_text(library, encoding='utf-8')
            assert missing in run(*command, status=1).stderr
            assert not target.exists() and not state.exists()
            run(*command, '--no-bundle')
            assert (target.parent / (name + '.nil')).is_file()
            src.write_text(valid, encoding='utf-8')
            run(*command)
            assert run(target).stdout == 'entry\n'
            saved = state.read_bytes()
            src.write_text(library, encoding='utf-8')
            assert missing in run(*command, status=1).stderr
            assert state.read_bytes() == saved and run(target).stdout == 'entry\n'
            src.write_text(valid, encoding='utf-8')
            assert 'up to date:' in run(*command).stderr

            print(f"Completed {language} in {time.monotonic() - started:.1f}s", flush=True)

        reject("more than one 'main' entry point", '--no-typecheck', *sources.values())
        for main_source in ('fn main<T>() -> i32\n return 0\nend fn\n',
                            '@if_test_mode\nfn main() -> void\nend fn\n'):
            sources['ny'].write_text(main_source, encoding='utf-8')
            reject(missing, sources['ny'])
    print(f'Bundle entry, publication and cache checks passed in {checks} invocations')


if __name__ == '__main__':
    main()
