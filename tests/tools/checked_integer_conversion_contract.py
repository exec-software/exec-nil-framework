#!/usr/bin/env python3
"""Native checked integer providers require exact parameter and Result layouts."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def counted_sources():
    yield 'ny', r"""import nil.std.core
fn main() -> i32
    match Convert.try_to_i32("12\0x")
        Result.Ok(_) -> return 1
        Result.Error(reason) -> println(reason)
    end match
    match Convert.try_to_i64("12\0x")
        Result.Ok(_) -> return 2
        Result.Error(reason) -> println(reason)
    end match
    println($"visible\0hidden {1}")
    return 0
end fn
"""
    yield 'matrix', """book tests.checked-integer-nul
read everything from nil.std.core
main returns override integer begin paragraph
    consider Convert.try-to-i32 with "12\0x"
        when Result.Ok holding ignored then give 1
        when Result.Error holding reason then say reason
    end consider
    consider Convert.try-to-i64 with "12\0x"
        when Result.Ok holding ignored then give 2
        when Result.Error holding reason then say reason
    end consider
    say formatted "visible\0hidden {1}"
    give 0
end paragraph
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--stdlib', type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    if args.llvm == 'OFF':
        print('Native conversion ABI checks require LLVM')
        return 77
    compiler, stdlib = args.compiler.resolve(), args.stdlib.resolve()
    environment = os.environ.copy()
    for name in ('NY_LIBRARY_PATH', 'NIL_LIBRARY_PATH', 'NY_STDLIB_PATH',
                 'NIL_STDLIB_PATH', 'NY_LEX_DUMP', 'NY_PARSE_TRACE'):
        environment.pop(name, None)
    # The ordinary canonical Result comes from core. Each malformed provider
    # changes one boundary independently. Provider declarations are now checked
    # before LLVM lowering, while native artifact-preservation controls remain.
    cases = (
        ('wrong-input', 'i64', 'value: i32', 'Result<i64, text>', '1'),
        ('wrong-success', 'i64', 'value: text', 'Result<i32, text>', '"1"'),
        ('wrong-error', 'i64', 'value: text', 'Result<i64, i64>', '"1"'),
        ('wrong-arity', 'i64', 'first: text, second: text', 'Result<i64, text>', '"1", "2"'),
        ('wrong-return', 'i64', 'value: text', 'i64', '"1"'),
        ('i32-wrong-success', 'i32', 'value: text', 'Result<i64, text>', '"1"'),
    )
    checks = 0
    with tempfile.TemporaryDirectory(prefix='nil-checked-integer-abi-') as directory:
        root = Path(directory)
        sources = []
        for name, width, parameters, result, arguments in cases:
            path = root / f'{name}.ny'
            path.write_text('import nil.std.core\n'
                            f'@intrinsic("convert.try_to_{width}")\n'
                            f'fn malformed({parameters}) -> {result}\nend fn\n'
                            'fn main() -> i32\n'
                            f'let parsed = malformed({arguments})\n'
                            'return 0\nend fn\n', newline='\n')
            sources.append((path, f'convert.try_to_{width} requires the standard Result ABI '
                                  f'(text) -> nil::std::core::Result<{width},text>'))
        for path, message in sources:
            for flags in (('--native',), ('--native', '--jit')):
                output = root / ('protected-output.exe' if os.name == 'nt' else 'protected-output')
                output.write_bytes(b'previous artifact')
                command = [compiler, '--quiet', '--no-stdlib', '--sdk-path', stdlib,
                           *flags, '--output', output, path]
                result = subprocess.run(command, cwd=root, env=environment,
                                        capture_output=True, text=True, timeout=30)
                assert result.returncode == 1 and not result.stdout and message in result.stderr, (
                    command, result.returncode, result.stdout, result.stderr, message)
                assert output.read_bytes() == b'previous artifact', command
                checks += 1
        # Both parsers must consume the full span. A C string view would
        # incorrectly accept the prefix 12. Matrix literals use a raw zero.
        expected = (b"convert.try_to_i32: value contains a digit outside the requested base\n"
                    b"convert.try_to_i64: value contains a digit outside the requested base\n"
                    b"visible\0hidden 1\n")
        for language, source in counted_sources():
            path = root / f'counted.{language}'
            path.write_bytes(source.encode('utf-8'))
            output = root / ('counted.exe' if os.name == 'nt' else 'counted')
            for flags in (('--native',), ('--native', '--jit')):
                command = [compiler, '--quiet', '--no-stdlib', '--sdk-path', stdlib,
                           *flags, '--output', output, path]
                result = subprocess.run(command, cwd=root, env=environment,
                                        capture_output=True, timeout=60)
                if '--jit' not in flags:
                    assert result.returncode == 0 and not result.stdout and not result.stderr, result
                    result = subprocess.run([output], cwd=root, env=environment,
                                            capture_output=True, timeout=30)
                stdout = result.stdout.replace(b'\r\n', b'\n') if os.name == 'nt' else result.stdout
                assert result.returncode == 0 and stdout == expected and not result.stderr, result
                checks += 1
    print(f'{checks} checked integer ABI and counted text checks passed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
