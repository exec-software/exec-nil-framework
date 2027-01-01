#!/usr/bin/env python3
"""Verify x86-64 freestanding register policy in LLVM IR and in the emitted ELF."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

from native_symbol_surface import object_profile


TARGET = 'x86_64-unknown-none-elf'
REQUIRED = ('--freestanding', '--unmanaged', '--no-red-zone')
OPTION = '--general-regs-only'
DISABLED = {'-x87', '-mmx', '-sse', '-sse2', '-avx'}

# An integer argument list longer than the calling convention's register
# window lets LLVM combine consecutive stack transfers into SIMD copies.
# The optimizer can also legitimately choose scalar copies on its own.
PARAMS = [f'v{i}' for i in range(24)]
INTEGERS = f"""fn total({', '.join(p + ': i64' for p in PARAMS)}) -> i64
    return {' + '.join(PARAMS)}
end fn
fn main() -> i32
    return total({', '.join(str(i + 1) for i in range(len(PARAMS)))}) as i32
end fn
"""

# Even when LLVM represents an unused floating argument as an integer word,
# the function's public NIL signature is outside the requested profile.
REJECT = {
    'argument': '''fn accept(number: f64) -> i32
    return 7
end fn
fn main() -> i32
    return accept(1.25)
end fn
''',
    'double': '''fn main() -> i32
    let input: i64 = 17
    return ((input as f64) / 2.5) as i32
end fn
''',
    'single': '''fn main() -> i32
    let input: i64 = 17
    return ((input as f32) / (2.5 as f32)) as i32
end fn
''',
    'assembly': '''fn main() -> i32
    asm "x86_64", "nop" () end asm
    return 0
end fn
''',
}


def check_ir(path, restricted):
    ir = path.read_text(encoding='utf-8')
    assert f'target triple = "{TARGET}"' in ir, path
    groups = dict(re.findall(r'^attributes #(\d+) = \{ (.*) \}$', ir, re.MULTILINE))
    definitions = [line for line in ir.splitlines() if line.startswith('define ')]
    assert any('@__ny_entry(' in d for d in definitions), definitions
    assert any(d.count('i64 %') == len(PARAMS) for d in definitions), definitions
    for definition in definitions:
        # Looking only at module text could miss one unprotected helper.
        group = re.search(r'\) #(\d+)\b', definition)
        assert group, definition
        attrs = groups[group.group(1)]
        assert 'noredzone' in attrs.split(), (definition, attrs)
        assert ('noimplicitfloat' in attrs.split()) == restricted, (definition, attrs)
        match = re.search(r'"target-features"="([^"]*)"', attrs)
        features = set(match.group(1).split(',')) if match else set()
        assert (DISABLED <= features) == restricted, (definition, attrs)
        if restricted:
            assert not {'+' + name[1:] for name in DISABLED} & features, attrs
    return len(definitions)


# Both GNU and LLVM objdump use AT&T syntax by default. Some x87 instructions
# and vector-state operations have no explicit register operand at all.
REGISTER = re.compile(r'%(?:[xyz]?mm\d+|k\d+|tmm\d+|st\b)')
IMPLICIT = re.compile(r'^(?:f(?!s\b)\w+|wait|emms|vzero(?:upper|all)|v?(?:ld|st)mxcsr|x(?:save|rstor)\w*)\b')


def non_general(text):
    assert '<__ny_entry>:' in text, text[:500]
    instructions = []
    for match in re.finditer(r'^\s*[0-9a-f]+:\s+(.+)$', text.lower(), re.MULTILINE):
        instruction = match.group(1).split('#', 1)[0].strip()
        assert not instruction.startswith(('<unknown>', '(bad)', '.byte')), instruction
        instructions.append(instruction)
    assert any(re.match(r'ret[qwl]?\b', op) for op in instructions), text[:500]
    return [op for op in instructions if REGISTER.search(op) or IMPLICIT.match(op)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('compiler', 'assembler', 'objdump'):
        parser.add_argument('--' + name, required=True, type=Path)
    args = parser.parse_args()
    cc, assembler, objdump = (p.resolve(strict=True) for p in (args.compiler, args.assembler, args.objdump))
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('NY_', 'NIL_'))}
    with tempfile.TemporaryDirectory(prefix='nil general registers ') as directory:
        root = Path(directory)

        def run(*command, reject=False):
            result = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True, timeout=90)
            context = (result.args, result.returncode, result.stderr[:1200], result.stdout[:500])
            if reject:
                assert result.returncode in (1, 2) and OPTION in result.stderr, context
            else:
                assert result.returncode == 0, context
            return result.stdout

        def compile_ny(name, body):
            source = root / (name + '.ny')
            source.write_text(body, encoding='utf-8')
            artifact = source.with_suffix('.nil')
            run(cc, '--quiet', '--no-stdlib', '--no-bundle', source, '-o', artifact)
            return artifact

        def assemble(name, restricted):
            obj = root / (name + '.o')
            ir = root / (name + '.ll')
            run(assembler, *([OPTION] if restricted else []), *REQUIRED, '--code-model', 'large',
                '--target', TARGET, '--emit-llvm', ir, integers, '-o', obj)
            assert object_profile(obj) == ('ELF', 'x86_64'), obj
            count = check_ir(ir, restricted)
            disassembly = run(objdump, '-d', '--no-show-raw-insn', obj)
            return obj, ir, count, non_general(disassembly)

        integers = compile_ny('integers', INTEGERS)
        _, _, _, baseline = assemble('ordinary', False)
        obj, ir, count, violations = assemble('restricted', True)
        assert not violations, violations[:10]

        direct = root / 'direct.o'
        run(cc, '--quiet', '--no-stdlib', '--emit-object', '--cfg-target=anomalous/x86_64',
            OPTION, integers.with_suffix('.ny'), '-o', direct)
        assert not non_general(run(objdump, '-d', '--no-show-raw-insn', direct))
        # A one-operand LOAD_LOCAL names a variable, not its type.
        named = compile_ny('named', 'fn main() -> i32\nlet F64: i32 = 42\nreturn F64\nend fn\n')
        run(assembler, OPTION, *REQUIRED, '--target', TARGET, named, '-o', root / 'named.o')

        previous = {path: path.read_bytes() for path in (integers, obj, ir)}
        refusals = 0

        def reject(source=integers, flags=REQUIRED, target=TARGET, ir_path=ir):
            nonlocal refusals
            run(assembler, OPTION, *flags, '--code-model', 'large', '--target', target,
                '--emit-llvm', ir_path, source, '-o', obj, reject=True)
            for path, data in previous.items():
                assert path.read_bytes() == data, (source, flags, target, path)
            refusals += 1

        reject(flags=(*REQUIRED, OPTION))
        for missing in REQUIRED:
            reject(flags=[flag for flag in REQUIRED if flag != missing])
        for target in ('x86_64-pc-windows-msvc', 'x86_64-apple-macosx11.0.0',
                       'aarch64-unknown-linux-gnu', 'x86_64-unknown-linux-gnux32'):
            reject(target=target)
        for alias in (integers, obj):
            reject(ir_path=alias)
        for name, body in REJECT.items():
            artifact = compile_ny(name, body)
            # Every negative fixture is legal in the ordinary build.
            run(assembler, *REQUIRED, '--code-model', 'large', '--target', TARGET, artifact,
                '-o', root / (name + '.o'))
            reject(source=artifact)

    print(f'General registers only: {count} checked definitions, {len(baseline)} ordinary and '
          f'{len(violations)} restricted non-general instructions, {refusals} rejected requests')


if __name__ == '__main__':
    main()
