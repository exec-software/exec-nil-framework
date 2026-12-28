#!/usr/bin/env python3
"""Check the hosted process.run declaration and record used by the assembler."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', required=True, type=Path)
    parser.add_argument('--assembler', required=True, type=Path)
    parser.add_argument('--nilstd', required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='nil-process-abi-') as directory:
        work = Path(directory)
        module = work / 'capture.nil'
        obj = work / ('capture.obj' if os.name == 'nt' else 'capture.o')
        source = Path(__file__).resolve().with_name('process_capture.ny')
        subprocess.run([args.compiler, '--quiet', '--no-bundle', '-I', args.nilstd,
                        '-o', module, source], cwd=work, check=True, timeout=60)
        text = module.read_text(encoding='utf-8')
        assemble = [args.assembler, '-o', obj, module]
        for flags in ([], ['--unmanaged']):
            subprocess.run([*assemble, *flags], cwd=work, check=True, timeout=60)
            if not obj.stat().st_size:
                raise AssertionError('assembler produced an empty object')

        def reject(case, content, *flags):
            if content == text and not flags:
                raise AssertionError(f'{case} did not change the declaration')
            module.write_text(content, encoding='utf-8')
            obj.write_bytes(b'last good object')
            result = subprocess.run([*assemble, *flags], cwd=work, capture_output=True,
                                    text=True, timeout=60)
            if result.returncode != 1 or 'process.run requires' not in result.stderr:
                raise AssertionError((case, result.returncode, result.stderr))
            if obj.read_bytes() != b'last good object':
                raise AssertionError(f'{case} replaced an existing object')

        record = 'nil::std::system::process::process_result'
        reject('foreign record', text.replace(record, 'app::process_result'))
        reject('wrong field', text.replace('    stderr: text', '    stderr: i64'))
        reject('wrong exit width', text.replace('    exit_code: i64', '    exit_code: i32'))
        reject('wrong payload', text.replace('    Ok: ' + record, '    Ok: i64'))
        reject('wrong args', text.replace('args: array<text>, timeout_ms:', 'args: array<i64>, timeout_ms:'))
        reject('wrong timeout', text.replace('timeout_ms: i64) -> nil::std::core::Result<' + record,
                                             'timeout_ms: i32) -> nil::std::core::Result<' + record))
        reject('freestanding', text, '--freestanding')
        print('process.run ABI passed for managed and unmanaged objects and seven rejected variants')


if __name__ == '__main__':
    main()
