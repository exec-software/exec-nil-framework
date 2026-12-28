#!/usr/bin/env python3
"""Check native declarations for terminal reads and identity-bound file I/O."""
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
        rejected = 0

        def check(intrinsic, arguments, requirement, changes):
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
            for flags in ([], ['--unmanaged']):
                obj.unlink(missing_ok=True)
                subprocess.run([*assemble, *flags], cwd=work, check=True, timeout=60)
                if not obj.stat().st_size:
                    raise AssertionError(f'{intrinsic} produced an empty object')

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

            for before, after, *argument in changes:
                if text.count(before) != 1:
                    raise AssertionError(f'{intrinsic}: expected one occurrence of {before!r}')
                changed = text.replace(before, after)
                # For a changed text parameter, supply an integer at its call
                # site too. Otherwise caller checking masks the ABI diagnostic.
                if argument:
                    start = changed.index('function main -> i32:')
                    end = changed.index('end function', start)
                    pushes = re.compile(r'PUSH_CONST_STR S[0-9]+').finditer(changed, start, end)
                    pushed = list(pushes)[argument[0]]
                    changed = changed[:pushed.start()] + 'PUSH_CONST 0' + changed[pushed.end():]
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
        check('terminal.read_available', '0', 'its exact ordinary-I/O ABI and enum schema', [
            ('read_available(timeout_ms: i64)', 'read_available(timeout_ms: i32)'),
            ('enum nil::std::core::Result<text,text>\n    Ok: text',
             'enum nil::std::core::Result<text,text>\n    Ok: i64'),
            ('read_available(timeout_ms: i64) -> nil::std::core::Result<text,text>',
             'read_available(timeout_ms: i64) -> nil::std::core::Result<i64,text>'),
        ])
        print(f'Hosted I/O ABI passed for six managed/unmanaged objects and {rejected} rejected variants')


if __name__ == '__main__':
    main()
