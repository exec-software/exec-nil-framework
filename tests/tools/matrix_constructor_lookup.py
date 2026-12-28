#!/usr/bin/env python3
"""Keep Matrix constructor names independent of folded lexical values (F84)."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PROVIDERS = {
    'models.ny': '''module models
pub struct TextModel
    content: i32
end struct
pub struct Parcel<T>
    item: T
end struct
pub type DataBox<T> = Parcel<T>
''',
    'model_kit.ny': '''module model_kit
pub use models::{TextModel, DataBox}
''',
    'hidden.ny': '''module hidden
struct TextModel
    secret: i32
end struct
''',
    'another.matrix': '''book another
public TextModel begin record
    field content as override integer
end record
''',
}

CLIENT = '''book client
read model_kit
read models

Local-Record begin record
    field content as override integer
end record

checked receives TextModel as override integer returns override integer begin paragraph
    value fresh is build TextModel with content being text-model
    give fresh.content
end paragraph

main returns override integer begin paragraph
    value text-model is 17
    value fresh is build TextModel with content being 42
    say fresh.content
    say TEXT_MODEL
    say checked with 19
    value known is build model_kit::TextModel with content being 23
    say known.content
    value data-box is 29
    value wrapped is build DataBox of override integer with item being data_box
    say wrapped.item
    value local is build LOCALRECORD with content being 31
    say local.content
    give 0
end paragraph
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('compiler', 'interpreter', 'stdlib'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    cc, vm, stdlib = (p.resolve(strict=True) for p in (args.compiler, args.interpreter, args.stdlib))
    harness = Path(__file__).resolve().parents[1] / 'routes/ny_route_matrix.py'
    routes = 'all' if args.llvm == 'ON' else 'text-interpreter,binary-interpreter,bundle-text,bundle-binary'
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NIL_', 'NY_'))}
    with tempfile.TemporaryDirectory(prefix='nil-constructor-') as tmp:
        root = Path(tmp)
        library = root / 'providers'
        library.mkdir()
        common = [cc, '--no-stdlib', '-I', library, '-I', stdlib]
        artifact = root / 'app.nil'
        client = root / 'client.matrix'
        expected = root / 'expected.stdout'
        expected.write_text('42\n17\n19\n23\n29\n31\n', encoding='utf-8')
        checks = 0

        def run(*command, status=0):
            nonlocal checks
            result = subprocess.run(command, cwd=root, env=env, timeout=90,
                                    text=True, capture_output=True, stdin=subprocess.DEVNULL)
            assert result.returncode == status, (command, result.returncode, result.stdout[:1200], result.stderr)
            checks += 1
            return result

        def program(imports, body):
            return (f'book client\n{imports}\nmain returns override integer begin paragraph\n'
                    f'{body}\ngive 0\nend paragraph\n')

        def reject(source, *fragments, unchecked=False, client=client):
            client.write_text(source, encoding='utf-8')
            report = json.loads(run(*common, '--analyze', client, status=1).stdout)
            errors = [d['message'] for d in report['diagnostics'] if d['severity'] == 'error']
            assert not report['success'] and any(all(f in msg for f in fragments) for msg in errors), errors
            for flags in ([], ['--no-typecheck']) if unchecked else ([],):
                artifact.write_bytes(b'previous build')
                err = run(*common, *flags, '--no-bundle', '-o', artifact, client, status=1).stderr
                assert all(f in err for f in fragments), err
                assert artifact.read_bytes() == b'previous build'

        def execute(source, output, client=client):
            client.write_text(source, encoding='utf-8')
            run(*common, '--quiet', '--no-bundle', '-o', artifact, client)
            result = run(vm, '--no-ai', '--strict-bounds', artifact)
            assert (result.stdout, result.stderr) == (output, ''), result

        # The collections library constructs the built-in range result.
        # Its intrinsic has no source record, unlike a user's own function.
        execute(program('read nil.std.collections', 'say 7'), '7\n')
        reject(program('TextModel returns override integer begin paragraph\ngive 1\nend paragraph',
                       'value fresh is build TextModel with content being 42'),
               'Unknown type', 'TextModel')

        for name, source in PROVIDERS.items():
            (library / name).write_text(source, encoding='utf-8')

        for form in ('source', 'binary'):
            if form == 'binary':
                for name in PROVIDERS:
                    path = library / name
                    run(*common, '--no-bundle', '--emit-binary-nil', '--emit-library',
                        '-o', path.with_suffix('.nil'), path)
                for name in PROVIDERS:
                    (library / name).unlink()

            client.write_text(CLIENT, encoding='utf-8')
            assert json.loads(run(*common, '--analyze', client).stdout)['success']
            run(sys.executable, harness, '--compiler', cc, '--interpreter', vm,
                '--source', client, '--expected-stdout', expected, '--expected-exit', '0',
                '--compiler-arg=-I', '--compiler-arg=' + str(library), '--routes', routes, '--strict',
                '--work-dir', root / (form + '-routes'), '--report-json', root / (form + '.json'))

            # The shared checker must still validate a record if a lexical
            # value has exactly the imported type's spelling in Ny.
            ny = root / 'client.ny'
            source = '''module client
import model_kit
fn main() -> i32
    let TextModel = 18
    let fresh = TextModel { content: TextModel }
    println(fresh.content)
    println(TextModel)
    return 0
end fn
'''
            execute(source, '18\n18\n', client=ny)
            reject(source.replace('content:', 'typo:'), 'unknown field', 'typo', client=ny)
            ny.unlink()

            body = ('value text-model is 17\nvalue fresh is build TextModel with content being 42\n'
                    'say fresh.content\nsay text_model')
            execute(program('read model_kit', body), '42\n17\n')
            execute(program('read hidden\nread model_kit', body), '42\n17\n')
            for imports in ('read hidden', 'read TextModel from hidden'):
                reject(program(imports, body.replace('content', 'secret')),
                       'hidden::TextModel', 'private', unchecked=True)
            reject(program('read hidden', body.replace('build TextModel', 'build hidden::TextModel')
                           .replace('content', 'secret')), 'hidden::TextModel', 'private', unchecked=True)
            execute(program('read model_kit\nread another\nread TextModel from model_kit', body), '42\n17\n')
            execute(program('read model_kit', '''value text-model is 43
attempt
    raise TextModel with content being text_model
caught TextModel as issue
    say issue.content
end attempt'''), '43\n')
            for spelling in ('text-model', 'TextModel'):
                reject(program('read model_kit', f'value {spelling} is 17\n'
                               'value fresh is build TextModel with typo being 42'),
                       'unknown field', 'typo')
            reject(program('', 'value TextModel is 17\nvalue fresh is build TextModel with content being 42'),
                   'Unknown type', 'TextModel')
            for first, second in (('model_kit', 'another'), ('another', 'model_kit')):
                for shape in ('read {}', 'read TextModel from {}'):
                    imports = shape.format(first) + '\n' + shape.format(second)
                    reject(program(imports, body), 'Ambiguous imported type', 'another::TextModel',
                           'models::TextModel', unchecked=True)

        print(f'Matrix constructor selection passed {checks} checks with source and binary libraries')


if __name__ == '__main__':
    main()
