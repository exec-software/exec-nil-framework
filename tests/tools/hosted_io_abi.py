#!/usr/bin/env python3
"""Check native declarations for terminal reads and rooted file I/O."""
import argparse
import os
import re
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', required=True, type=Path)
    parser.add_argument('--assembler', required=True, type=Path)
    parser.add_argument('--nilstd', required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='nil-hosted-io-abi-') as directory:
        work = Path(directory)
        source = work / 'probe.ny'
        module = work / 'probe.nil'
        obj = work / ('probe.obj' if os.name == 'nt' else 'probe.o')
        assemble = [args.assembler.resolve(), '-o', obj, module]
        accepted = 0
        rejected = 0

        def check(intrinsic, arguments, requirement, changes, *, listing=False):
            # Reach exactly one host operation so another rejection cannot
            # mask a missed signature check, including in freestanding mode.
            book, name = intrinsic.split('.')
            source.write_text(f"""module nil.tests.hosted_io_abi
import nil.std.core
import nil.std.io.{book}

fn main() -> i32
    let response = nil::std::io::{name}({arguments})
    return 0
end fn
""", encoding='utf-8')
            subprocess.run([args.compiler.resolve(), '--quiet', '--no-bundle',
                            '-I', args.nilstd.resolve(), '-o', module, source],
                           cwd=work, check=True, timeout=60)
            text = module.read_text(encoding='utf-8')

            def accept(content):
                nonlocal accepted
                module.write_text(content, encoding='utf-8')
                for flags in ([], ['--unmanaged']):
                    obj.unlink(missing_ok=True)
                    subprocess.run([*assemble, *flags], cwd=work, check=True, timeout=60)
                    if not obj.stat().st_size:
                        raise AssertionError(f'{intrinsic} produced an empty object')
                    accepted += 1

            def reject(case, content, *flags):
                nonlocal rejected
                module.write_text(content, encoding='utf-8')
                obj.write_bytes(b'last good object')
                result = subprocess.run([*assemble, *flags], cwd=work, capture_output=True,
                                        text=True, timeout=60)
                message = f'[NativeCodegen] {intrinsic} requires {requirement}'
                if result.returncode != 1 or message not in result.stderr:
                    raise AssertionError((intrinsic, case, result.returncode, result.stderr))
                if obj.read_bytes() != b'last good object':
                    raise AssertionError(f'{intrinsic} {case} replaced an existing object')
                rejected += 1

            accept(text)
            if listing:
                # Record layout follows the declared field order. A structurally
                # identical record in another namespace is still the wrong type.
                accept(text.replace(entry_fields, reordered_fields))
                reject('foreign entry', text.replace('nil::std::io::RootedDirectoryEntry',
                                                     'nil::tests::RootedDirectoryEntry'))
            for before, after, *argument in changes:
                if text.count(before) != 1:
                    raise AssertionError(f'{intrinsic}: expected one occurrence of {before!r}')
                changed = text.replace(before, after)
                # Keep the call site consistent with a changed handle type so
                # caller checking cannot mask the intrinsic ABI diagnostic.
                if argument:
                    start = changed.index('function main -> i32:')
                    end = changed.index('end function', start)
                    main = changed[start:end]
                    if argument[0] == 'content':
                        main = re.sub(r'(CAST +|NEW_ARRAY_LITERAL 1 )u8\b', r'\g<1>i64', main)
                    else:
                        pushes = re.finditer(r'PUSH_CONST_STR S[0-9]+', main)
                        pushed = list(pushes)[argument[0]]
                        main = main[:pushed.start()] + 'PUSH_CONST 0' + main[pushed.end():]
                    changed = changed[:start] + main + changed[end:]
                reject(after, changed)
            reject('freestanding', text, '--freestanding')

        schema = ' with the exact hosted record schema'
        check('file.inspect_rooted_directory', '"/"',
              '(text) -> Result<RootedDirectory,text>' + schema, [
                  ('inspect_rooted_directory(root: text)', 'inspect_rooted_directory(root: i64)', 0),
                  ('    identity: text', '    identity: i64'),
                  ('    Ok: nil::std::io::RootedDirectory\n', '    Ok: text\n'),
              ])
        check('file.read_verified_rooted_snapshot', '"/", "identity", "sample", 512',
              '(text,text,text,i64) -> Result<FileSnapshot,text>' + schema, [
                  ('read_verified_rooted_snapshot(root: text, root_identity: text',
                   'read_verified_rooted_snapshot(root: text, root_identity: i64', 1),
                  ('root_identity: text, relative: text, maximum_bytes: i64)',
                   'root_identity: text, relative: text, maximum_bytes: i32)'),
                  ('    content: array<u8>', '    content: array<i64>'),
                  ('    modified_ms: i64\n    sha256:', '    modified_ms: i32\n    sha256:'),
                  ('    Ok: nil::std::io::FileSnapshot\n', '    Ok: text\n'),
              ])
        entry_fields = '    name: text\n    kind: text\n    size: i64\n    modified_ms: i64\n'
        reordered_fields = '    modified_ms: i64\n    kind: text\n    size: i64\n    name: text\n'
        for verified in (False, True):
            qualifier = 'verified_' if verified else ''
            root = 'root: text, root_identity: text' if verified else 'root: text'
            wrong_root = 'root: text, root_identity: i64' if verified else 'root: i64'
            arguments = '"/", "identity", "sample"' if verified else '"/", "sample"'
            paths = 'text,text,text' if verified else 'text,text'
            name = f'list_{qualifier}rooted_directory'
            signature = f'{name}({root}, relative: text, maximum_entries: i64)'
            check('file.' + name, arguments + ', 512',
                  f'({paths},i64) -> Result<array<RootedDirectoryEntry>,text>' + schema, [
                      (signature, signature.replace(root, wrong_root), int(verified)),
                      (signature, signature.replace('i64', 'u64')),
                      (entry_fields, entry_fields.replace('name: text', 'name: i64')),
                      (entry_fields, entry_fields.replace('kind:', 'type:')),
                      (entry_fields, entry_fields.replace('size: i64', 'size: u64')),
                      (entry_fields, entry_fields.replace('    modified_ms: i64\n', '')),
                      (entry_fields, entry_fields + '    extra: text\n'),
                      ('    Ok: array<nil::std::io::RootedDirectoryEntry>\n', '    Ok: array<u8>\n'),
                  ], listing=True)
            name = f'replace_{qualifier}rooted_snapshot'
            signature = (f'{name}({root}, relative: text, expected_sha256: text, '
                         'content: array<u8>, maximum_bytes: i64)')
            check('file.' + name, arguments + ', "digest", [0 as u8], 512',
                  f'({paths},text,array<u8>,i64) -> Result<text,text>', [
                      (signature, signature.replace(root, wrong_root), int(verified)),
                      (signature, signature.replace('expected_sha256: text', 'expected_sha256: i64'),
                       2 + int(verified)),
                      (signature, signature.replace('array<u8>', 'array<i64>'), 'content'),
                      (signature, signature.replace('i64', 'u64')),
                      ('enum nil::std::core::Result<text,text>\n    Ok: text',
                       'enum nil::std::core::Result<text,text>\n    Ok: i64'),
                      (signature + ' -> nil::std::core::Result<text,text>',
                       signature + ' -> nil::std::core::Result<i64,text>'),
                  ])
        check('terminal.read_available', '0', 'its exact ordinary-I/O ABI and enum schema', [
            ('read_available(timeout_ms: i64)', 'read_available(timeout_ms: i32)'),
            ('enum nil::std::core::Result<text,text>\n    Ok: text',
             'enum nil::std::core::Result<text,text>\n    Ok: i64'),
            ('read_available(timeout_ms: i64) -> nil::std::core::Result<text,text>',
             'read_available(timeout_ms: i64) -> nil::std::core::Result<i64,text>'),
        ])
        print(f'Hosted I/O ABI passed for {accepted} managed/unmanaged objects and {rejected} rejected variants')


if __name__ == '__main__':
    main()
