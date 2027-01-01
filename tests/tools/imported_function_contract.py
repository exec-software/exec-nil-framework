#!/usr/bin/env python3
"""NIL-0035. Both front ends must choose the same unique function or diagnose the collision."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def program(language, imports, body):
    if language == 'ny':
        return f'module client\n{imports}\nfn main() -> i32\n{body}\nreturn 0\nend fn\n'
    return (f'book client\n{imports}\nmain returns override integer begin paragraph\n'
            f'{body}\ngive 0\nend paragraph\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('compiler', 'interpreter', 'stdlib'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    compiler, interpreter, stdlib = (path.resolve(strict=True) for path in
                                     (args.compiler, args.interpreter, args.stdlib))
    harness = Path(__file__).resolve().parents[1] / 'routes/ny_route_matrix.py'
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NIL_', 'NY_'))}
    with tempfile.TemporaryDirectory(prefix='nil-imported-functions-') as directory:
        root = Path(directory)
        common = [compiler, '--no-stdlib', '-I', root, '-I', stdlib]
        artifact = root / 'program.nil'
        checks = 0

        def run(*command, status=0):
            nonlocal checks
            result = subprocess.run(command, cwd=root, env=env, timeout=90,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True)
            assert result.returncode == status, (command, result.returncode, result.stdout, result.stderr)
            checks += 1
            return result

        def reject(path, candidates):
            report = json.loads(run(*common, '--analyze', path, status=1).stdout)
            errors = [d for d in report['diagnostics'] if 'ambiguous imported' in d['message'].lower()]
            assert not report['success'] and len(errors) == 1, report['diagnostics']
            failure = errors[0]
            assert 'qualif' in failure['hint'].lower(), failure
            for candidate in candidates:
                assert failure['message'].count(candidate) == 1, failure
            assert 'infer generic' not in str(report['diagnostics']).lower(), report['diagnostics']
            for flags in ([], ['--no-typecheck']):
                artifact.write_bytes(b'previous build')
                err = run(*common, *flags, '--no-bundle', '-o', artifact, path, status=1).stderr
                assert all(candidate in err for candidate in candidates), err
                assert artifact.read_bytes() == b'previous build'
            return failure['message']

        def execute(path, expected):
            run(*common, '--no-bundle', '-o', artifact, path)
            result = run(interpreter, '--no-ai', artifact)
            assert (result.stdout, result.stderr) == (expected, ''), (path.read_text(), result)

        (root / 'alpha.ny').write_text('module alpha\npub fn measure() -> i32\nreturn 10\nend fn\n')
        (root / 'beta.matrix').write_text('book beta\npublic measure returns override integer begin paragraph\n'
                                           'give 20\nend paragraph\n')
        (root / 'facade.ny').write_text('module facade\npub use alpha::{measure}\n')
        (root / 'aaa_hidden.ny').write_text('module aaa_hidden\nfn measure() -> i32\nreturn 99\nend fn\n')
        names = ('alpha::measure', 'beta::measure')

        for language in ('ny', 'matrix'):
            path = root / ('client.' + language)
            ny = language == 'ny'
            call = 'println(measure())' if ny else 'say measure with nothing'
            plain = 'import {}' if ny else 'read {}'
            glob = 'use {}::*' if ny else 'read everything from {}'
            named = 'import {}::{{measure}}' if ny else 'read measure from {}'
            for shape in (plain, glob, named):
                messages = []
                for order in (('alpha', 'beta'), ('beta', 'alpha')):
                    imports = '\n'.join(shape.format(module) for module in order)
                    path.write_text(program(language, imports, call))
                    messages.append(reject(path, names))
                assert messages[0] == messages[1], messages
                # Two paths to one declaration, including two selectors, are harmless.
                imports = shape.format('alpha') + '\n' + shape.format('facade')
                path.write_text(program(language, imports, call))
                execute(path, '10\n')

            for modules in ((plain.format('alpha'), named.format('beta')),
                            (named.format('beta'), plain.format('alpha')),
                            (plain.format('aaa_hidden'), plain.format('beta'))):
                path.write_text(program(language, '\n'.join(modules), call))
                execute(path, '20\n')
            both = plain.format('alpha') + '\n' + plain.format('beta')
            local = ('fn measure() -> i32\nreturn 30\nend fn' if ny else
                     'measure returns override integer begin paragraph\ngive 30\nend paragraph')
            path.write_text(program(language, both + '\n' + local, call))
            execute(path, '30\n')

            # Qualified uses need no selector. Keep their distinct owners on all routes.
            imports = both + ('\nnamespace first = alpha' if ny else '\nread alpha as first')
            body = ('println(first.measure())\nprintln(beta::measure())' if ny else
                    'say first::measure with nothing\nsay beta::measure with nothing')
            path.write_text(program(language, imports, body))
            expected = root / 'expected.stdout'
            expected.write_text('10\n20\n')
            routes = 'all' if args.llvm == 'ON' else 'text-interpreter,binary-interpreter,bundle-text,bundle-binary'
            run(sys.executable, harness, '--compiler', compiler, '--interpreter', interpreter,
                '--source', path, '--expected-stdout', expected, '--expected-exit', '0',
                '--compiler-arg=-I', '--compiler-arg=' + str(root), '--routes', routes, '--strict',
                '--work-dir', root / (language + '-routes'), '--report-json', root / (language + '.json'))

        path = root / 'client.ny'
        imports = 'import alpha\nimport beta\nimport facade'
        path.write_text(program('ny', imports, 'let callback = measure\nprintln(callback())'))
        reject(path, names)
        path.write_text(program('ny', imports, 'let measure = beta::measure\nprintln(measure())'))
        execute(path, '20\n')
        # A module symbol with the spelling of a function must not
        # suppress an ambiguity, an explicit selector or a lexical binding.
        (root / 'measure.ny').write_text('module measure\npub fn measure() -> i32\nreturn 40\nend fn\n')
        for language in ('ny', 'matrix'):
            client = root / ('client.' + language)
            ny = language == 'ny'
            pair = ('use measure::*\nuse alpha::*' if ny else
                    'read everything from measure\nread everything from alpha')
            call = 'println(measure())' if ny else 'say measure with nothing'
            client.write_text(program(language, pair, call))
            reject(client, ('measure::measure', 'alpha::measure'))
            selector = 'use measure::{measure}' if ny else 'read measure from measure'
            client.write_text(program(language, pair + '\n' + selector, call))
            execute(client, '40\n')
            shadow = ('let measure = alpha::measure' if ny else
                      'value measure is the paragraph alpha::measure')
            client.write_text(program(language, pair, shadow + '\n' + call))
            execute(client, '10\n')
        (root / 'measure.ny').unlink()
        # No module declaration means the import scope is the root.
        path.write_text(imports + '\nfn main() -> i32\nreturn measure()\nend fn\n')
        reject(path, names)
        for extra, offered in (('', False), ('\nimport alpha::{measure}', True)):
            text = program('ny', imports + extra, 'println(meas())')
            path.write_bytes(text.encode())
            cursor = str(text.index('meas()') + 4)
            report = json.loads(run(*common, '--analyze', '--completion-at', cursor, path, status=1).stdout)
            items = report['completion']['items']
            assert any(item['name'] == 'measure' for item in items) == offered, items

        imports = 'import nil.std.collections\nimport nil.std.text\nimport ny.lang.text'
        path.write_text(program('ny', imports, 'println(length("hello"))'))
        reject(path, ('nil::std::collections::length', 'nil::std::text::length'))
        path.write_text(program('ny', imports + '\nnamespace t = ny.lang.text',
                                'println(t.length("hello"))\nprintln(nil::std::text::length("ok"))'))
        execute(path, '5\n2\n')
        path.write_text(program('ny', imports + '\nuse nil.std.text::{length}', 'println(length("text"))'))
        execute(path, '4\n')

        # A precompiled library must retain the same declaration identity
        # and visibility after its original source has gone away.
        for source in (root / 'alpha.ny', root / 'beta.matrix', root / 'aaa_hidden.ny'):
            run(*common, '--no-bundle', '--emit-binary-nil', '--emit-library',
                '-o', source.with_suffix('.nil'), source)
            source.unlink()
        for language in ('ny', 'matrix'):
            path = root / ('client.' + language)
            ny = language == 'ny'
            call = 'println(measure())' if ny else 'say measure with nothing'
            both = 'use alpha\nimport beta' if ny else 'read alpha\nread beta'
            path.write_text(program(language, both, call))
            reject(path, names)
            selected = 'use beta.{measure}' if ny else 'read measure from beta'
            path.write_text(program(language, both + '\n' + selected, call))
            execute(path, '20\n')
            path.write_text(program(language, both.replace('alpha', 'aaa_hidden'), call))
            execute(path, '20\n')
        print(f'imported function resolution: {checks} checks passed')


if __name__ == '__main__':
    main()
