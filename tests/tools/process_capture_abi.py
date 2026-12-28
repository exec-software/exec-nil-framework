#!/usr/bin/env python3
"""Check the hosted process intrinsic declarations and their return schemas."""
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
        assemble = [args.assembler, '-o', obj, module]

        def compile_valid(client):
            source = Path(__file__).resolve().with_name(client)
            subprocess.run([args.compiler, '--quiet', '--no-bundle', '-I', args.nilstd,
                            '-o', module, source], cwd=work, check=True, timeout=60)
            for flags in ([], ['--unmanaged']):
                obj.unlink(missing_ok=True)
                subprocess.run([*assemble, *flags], cwd=work, check=True, timeout=60)
                if not obj.stat().st_size:
                    raise AssertionError('assembler produced an empty object')
            return module.read_text(encoding='utf-8')

        def reject(case, content, *flags):
            if content == text and not flags:
                raise AssertionError(f'{case} did not change the declaration')
            module.write_text(content, encoding='utf-8')
            obj.write_bytes(b'last good object')
            result = subprocess.run([*assemble, *flags], cwd=work, capture_output=True,
                                    text=True, timeout=60)
            if result.returncode != 1 or f'{intrinsic} requires' not in result.stderr:
                raise AssertionError((case, result.returncode, result.stderr))
            if obj.read_bytes() != b'last good object':
                raise AssertionError(f'{case} replaced an existing object')

        intrinsic = 'process.run'
        text = compile_valid('process_capture.ny')
        record = 'nil::std::system::process::process_result'
        reject('foreign record', text.replace(record, 'app::process_result'))
        reject('wrong field', text.replace('    stderr: text', '    stderr: i64'))
        reject('wrong exit width', text.replace('    exit_code: i64', '    exit_code: i32'))
        reject('wrong payload', text.replace('    Ok: ' + record, '    Ok: i64'))
        reject('wrong args', text.replace('args: array<text>, timeout_ms:', 'args: array<i64>, timeout_ms:'))
        reject('wrong timeout', text.replace('timeout_ms: i64) -> nil::std::core::Result<' + record,
                                             'timeout_ms: i32) -> nil::std::core::Result<' + record))
        reject('freestanding', text, '--freestanding')
        intrinsic = 'process.run_foreground'
        text = compile_valid('process_foreground.ny')
        declaration = 'run_foreground(program: text, args: array<text>)'
        reject('foreground argument type', text.replace(declaration,
               'run_foreground(program: text, args: array<i64>)'))
        # Keep the CALL arity consistent so we reach intrinsic validation.
        with_timeout = text.replace(declaration,
            'run_foreground(program: text, args: array<text>, timeout_ms: i64)')
        call = 'CALL         nil__std__system__process__run_foreground '
        reject('foreground timeout', with_timeout.replace(call + '2', 'PUSH_CONST 0\n    ' + call + '3'))
        result = 'nil::std::core::Result<i64,text>'
        # Other imports share Result<i64,text>. Keep their declarations intact.
        signature = declaration + ' -> '
        foreign = 'app::Result<i64,text>'
        extra_enum = f'enum {foreign}\n    Ok: i64\n    Error: text\nend enum\n'
        alternate = text.replace('enum ' + result, extra_enum + 'enum ' + result)
        reject('foreground foreign enum', alternate.replace(signature + result, signature + foreign))
        reject('foreground status type', text.replace(signature + result,
               signature + 'nil::std::core::Result<i32,text>'))
        reject('foreground freestanding', text, '--freestanding')
        print('Process ABI passed for managed and unmanaged objects and twelve rejected variants')


if __name__ == '__main__':
    main()
