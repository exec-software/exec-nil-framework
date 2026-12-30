#!/usr/bin/env python3
"""Pin what a native object imports.

A relocatable object emitted for a program that uses no hosted facility must
import the native runtime ABI and nothing else. A freestanding or kernel
target supplies those hooks deliberately; anything beyond them it has to
satisfy with stubs it should never need, and a libc symbol arriving by
accident is exactly the kind of drift that is invisible on a hosted host.

The ELF symbol table is read directly. COFF and Mach-O use an explicitly
provided llvm-nm, with no demangling and only the Darwin ABI's one leading
underscore removed. The relocation checks apply only to ELF x86_64; the
import/export and LLVM-IR checks run on every supported object profile.
"""
from __future__ import annotations

import argparse
from functools import partial
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import tempfile

# The native runtime ABI an emitted object is allowed to require. Adding a
# name here widens the boundary every freestanding consumer must implement,
# so it is a deliberate decision rather than a test fixup.
runtime_abi = {
    'nyrt_abi_version',
    'nyrt_context_begin',
    'nyrt_context_end',
    'nyrt_fail',
    'nyrt_profile_site',
}

# Hosted concatenation must retain the resulting byte length, including
# interior zeros. Freestanding objects keep the existing region hooks.
concat_imports = {'nyrt_text_concat'}
freestanding_concat_imports = {'nyrt_str_length', 'nyrt_mem_copy', 'nyrt_alloc'}
compare_import = 'nyrt_str_compare'


def object_profile(path: Path) -> tuple[str, str]:
    """Validate a single supported relocatable object, never an archive/image."""
    data = path.read_bytes()
    if data.startswith(b'\x7fELF'):
        if len(data) < 64 or data[4:7] != b'\x02\x01\x01':
            raise AssertionError(f'expected ELF64 little-endian version 1: {path}')
        kind, machine = struct.unpack_from('<HH', data, 16)
        if kind != 1 or machine not in (62, 183):
            raise AssertionError(f'expected x86_64/arm64 ELF relocatable object: {path}')
        return 'ELF', 'x86_64' if machine == 62 else 'arm64'
    if data.startswith(b'\xcf\xfa\xed\xfe'):
        if len(data) < 32:
            raise AssertionError(f'truncated Mach-O header: {path}')
        cpu, _subtype, kind, commands, command_bytes = struct.unpack_from('<IIIII', data, 4)
        if (cpu not in (0x1000007, 0x100000c) or kind != 1 or not commands or
                commands > command_bytes // 8 or command_bytes > len(data) - 32):
            raise AssertionError(f'expected x86_64/arm64 Mach-O MH_OBJECT: {path}')
        return 'Mach-O', 'x86_64' if cpu == 0x1000007 else 'arm64'
    if len(data) >= 20:
        machine, sections, _timestamp, _symbols, _symbol_count, optional, flags = struct.unpack_from('<HHIIIHH', data)
        if (machine in (0x8664, 0xaa64) and sections and optional == 0 and
                not flags & 0x0002 and 20 + sections * 40 <= len(data)):
            return 'COFF', 'x86_64' if machine == 0x8664 else 'arm64'
    raise AssertionError(f'unsupported or malformed native relocatable object: {path}')


def nm_names(output: str, profile: tuple[str, str]) -> set[str]:
    names = set()
    for name in output.splitlines():
        # The fixture's ABI names are ASCII identifiers; prefixes such as an
        # archive/member heading, an address/type column, or demangled spaces
        # must never silently become a symbol. Preserve all language underscores.
        if not re.fullmatch(r'[A-Za-z_.$?@][A-Za-z_0-9.$?@]*', name):
            raise AssertionError(f'unexpected llvm-nm just-symbols output: {name!r}')
        if profile[0] == 'Mach-O':
            if not name.startswith('_'):
                raise AssertionError(f'Mach-O external symbol lacks Darwin ABI underscore: {name!r}')
            name = name[1:]
        if not name or name in names:
            raise AssertionError(f'empty or duplicate external symbol: {name!r}')
        names.add(name)
    return names


def undefined_symbols(path: Path, llvm_nm: Path | None = None) -> tuple[set[str], set[str]]:
    profile = object_profile(path)
    if profile[0] != 'ELF':
        if llvm_nm is None or not llvm_nm.is_file():
            raise AssertionError(f'{profile[0]} symbol checks require an explicit existing --llvm-nm executable')
        sets = []
        for selection in ('--undefined-only', '--defined-only'):
            command = [str(llvm_nm), '--format=just-symbols', '--extern-only',
                       '--no-demangle', selection, str(path)]
            result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                    text=True, timeout=30)
            if result.returncode or result.stderr:
                raise AssertionError((command, result.returncode, result.stdout, result.stderr))
            sets.append(nm_names(result.stdout, profile))
        return sets[0], sets[1]
    data = path.read_bytes()
    if data[:4] != b'\x7fELF':
        raise SystemExit(f'not an ELF object: {path}')
    if data[4] != 2 or data[5] != 1:
        raise SystemExit('expected a little-endian 64-bit object')
    section_offset, = struct.unpack_from('<Q', data, 0x28)
    section_size, section_count, names_index = struct.unpack_from('<HHH', data, 0x3a)

    def section(index: int):
        base = section_offset + index * section_size
        name, kind = struct.unpack_from('<II', data, base)
        offset, size = struct.unpack_from('<QQ', data, base + 0x18)
        link, = struct.unpack_from('<I', data, base + 0x28)
        entry_size, = struct.unpack_from('<Q', data, base + 0x38)
        return {'name': name, 'kind': kind, 'offset': offset, 'size': size,
                'link': link, 'entry_size': entry_size}

    names = section(names_index)

    def text(table_offset: int, index: int) -> str:
        end = data.index(b'\0', table_offset + index)
        return data[table_offset + index:end].decode('utf-8', 'replace')

    undefined: set[str] = set()
    exported: set[str] = set()
    for index in range(section_count):
        header = section(index)
        if text(names['offset'], header['name']) != '.symtab':
            continue
        strings = section(header['link'])
        if not header['entry_size']:
            raise SystemExit('symbol table has no entry size')
        for position in range(header['offset'], header['offset'] + header['size'],
                              header['entry_size']):
            name_index, info, _other, shndx = struct.unpack_from('<IBBH', data, position)
            if not name_index:
                continue
            name = text(strings['offset'], name_index)
            if shndx == 0:                     # SHN_UNDEF with a name
                undefined.add(name)
            elif info >> 4 == 1:               # STB_GLOBAL and defined here
                exported.add(name)
    return undefined, exported


def definitions_without_noredzone(ir: Path) -> list[str]:
    """Definitions in the IR whose attribute group lacks noredzone.

    Checked through the attribute groups the definitions actually reference,
    because the bare word appearing somewhere in the file would also be true
    if a single function carried it.
    """
    groups_with: set[str] = set()
    definitions: list[tuple[str, str]] = []
    for line in ir.read_text().splitlines():
        if line.startswith('attributes #'):
            name = line.split('=')[0].strip().removeprefix('attributes ')
            if 'noredzone' in line:
                groups_with.add(name)
        elif line.startswith('define'):
            head = line.split('{')[0].split()
            group = next((piece for piece in head if piece.startswith('#')), '')
            definitions.append((line.split('(')[0].split()[-1], group))
    assert definitions, f'no definitions found in {ir}'
    return [name for name, group in definitions if group not in groups_with]


def absolute_relocation_count(obj: Path) -> int:
    """Number of 32-bit absolute relocations in an ELF relocatable object.

    These are what confine an object to the low 4 GiB: the linker has nowhere
    to put a higher address, so the link fails rather than the program
    misbehaving. Read from the section headers directly, so the check needs no
    binutils.
    """
    if object_profile(obj) != ('ELF', 'x86_64'):
        raise AssertionError('32-bit absolute relocation check requires ELF x86_64')
    data = obj.read_bytes()
    if data[:4] != b'\x7fELF' or data[4] != 2 or data[5] != 1:
        raise SystemExit(f'expected a little-endian 64-bit object: {obj}')
    section_offset, = struct.unpack_from('<Q', data, 0x28)
    section_size, section_count, _ = struct.unpack_from('<HHH', data, 0x3a)
    r_x86_64_32, r_x86_64_32s = 10, 11
    total = 0
    for index in range(section_count):
        base = section_offset + index * section_size
        kind, = struct.unpack_from('<I', data, base + 4)
        if kind != 4:                      # SHT_RELA
            continue
        offset, size = struct.unpack_from('<QQ', data, base + 0x18)
        entry_size, = struct.unpack_from('<Q', data, base + 0x38)
        if not entry_size:
            continue
        for position in range(offset, offset + size, entry_size):
            info, = struct.unpack_from('<Q', data, position + 8)
            if info & 0xffffffff in (r_x86_64_32, r_x86_64_32s):
                total += 1
    return total


def emit(compiler: Path, assembler: Path, root: Path, name: str, source: str,
         freestanding: bool = False, no_red_zone: bool = False,
         code_model: str | None = None,
         ir: Path | None = None, llvm_nm: Path | None = None):
    path = root / f'{name}.ny'
    path.write_text(source, newline='\n')
    nil = root / f'{name}.nil'
    obj = root / f'{name}.o'
    assemble = [assembler, '--unmanaged']
    if freestanding:
        assemble.append('--freestanding')
    if no_red_zone:
        assemble.append('--no-red-zone')
    if code_model is not None:
        assemble += ['--code-model', code_model]
    if ir is not None:
        assemble += ['--emit-llvm', str(ir)]
    for command in ([compiler, '--no-stdlib', '--no-bundle', '--unmanaged', '-o', nil, path],
                    assemble + ['-o', obj, nil]):
        result = subprocess.run(list(map(str, command)), stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, (command, result.returncode, result.stdout, result.stderr)
    return undefined_symbols(obj, llvm_nm)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--assembler', type=Path, required=True)
    parser.add_argument('--llvm-nm', type=Path,
                        help='Explicit LLVM symbol reader, required for COFF and Mach-O objects')
    args = parser.parse_args()

    checks = 0
    with tempfile.TemporaryDirectory(prefix='nil-symbol-surface-') as directory:
        root = Path(directory)
        emit_case = partial(emit, args.compiler, args.assembler, root, llvm_nm=args.llvm_nm)
        trivial = 'fn main() -> i64 {\n    let total: i64 = 0;\n    return total;\n}\n'
        plain, plain_exports = emit_case('plain', trivial)
        profile = object_profile(root / 'plain.o')
        assert plain <= runtime_abi, (
            'an object that uses no hosted facility imports only the native runtime ABI; '
            f'unexpected: {sorted(plain - runtime_abi)}')
        checks += 1
        assert not (plain & concat_imports), (
            'the string concatenation helper must be emitted on demand, not in every object; '
            f'present: {sorted(plain & concat_imports)}')
        checks += 1

        # The helper still has to exist when a program actually concatenates,
        # or the first assertion would pass for the wrong reason.
        concatenating = ('fn main() -> i64 {\n    let a: text = "left";\n'
                         '    let b: text = "right";\n'
                         '    let joined: text = a + b;\n'
                         '    return 0;\n}\n')
        concat, _ = emit_case('concat',
                         concatenating)
        assert concat_imports <= concat, (
            'a concatenating program must still import the helper dependencies; '
            f'missing: {sorted(concat_imports - concat)}')
        checks += 1
        assert concat <= runtime_abi | concat_imports, (
            'concatenation must not widen the import surface further; '
            f'unexpected: {sorted(concat - runtime_abi - concat_imports)}')
        checks += 1

        # A freestanding object keeps the original region hooks. No hosted
        # text or C library imports may appear alongside them.
        free_concat, _ = emit_case('free_concat', concatenating, freestanding=True)
        assert freestanding_concat_imports <= free_concat, (
            'a freestanding concatenating program must reach memory through the '
            'runtime hooks; missing: '
            f'{sorted(freestanding_concat_imports - free_concat)}')
        checks += 1
        assert not (free_concat & concat_imports), (
            'a freestanding object must not import hosted text helpers; '
            f'present: {sorted(free_concat & concat_imports)}')
        checks += 1
        assert free_concat <= runtime_abi | freestanding_concat_imports, (
            'freestanding concatenation must not widen the import surface '
            'further; unexpected: '
            f'{sorted(free_concat - runtime_abi - freestanding_concat_imports)}')
        checks += 1

        # Both runtimes order text through the same hook. A host libc
        # comparison would stop at the first embedded zero.
        comparing = ('fn main() -> i64 {\n    let a: text = "left";\n'
                     '    let b: text = "right";\n'
                     '    if a == b then\n        return 1;\n    end if\n'
                     '    return 0;\n}\n')
        compare, _ = emit_case('compare', comparing)
        assert compare_import in compare, (
            'a hosted program that compares text must order bytes through '
            f'the runtime; imports: {sorted(compare)}')
        checks += 1
        assert compare <= runtime_abi | {compare_import}, (
            'comparison must not widen the hosted import surface further; '
            f'unexpected: {sorted(compare - runtime_abi - {compare_import})}')
        checks += 1

        free_compare, _ = emit_case('free_compare', comparing, freestanding=True)
        assert compare_import in free_compare, (
            'a freestanding program that compares text must order bytes '
            'through the runtime; imports: '
            f'{sorted(free_compare)}')
        checks += 1
        assert 'strcmp' not in free_compare, (
            'a freestanding object must import no libc symbol at all, and '
            f'strcmp is one; imports: {sorted(free_compare)}')
        checks += 1
        assert free_compare <= runtime_abi | {compare_import}, (
            'freestanding comparison must not widen the import surface '
            'further; unexpected: '
            f'{sorted(free_compare - runtime_abi - {compare_import})}')
        checks += 1

        # A hosted object is entered through the C runtime's main; a
        # freestanding one is entered through a named symbol instead, because
        # a target with no C runtime has nothing to call main for it and
        # should not have to recognise a wrapper by its shape.
        assert 'main' in plain_exports and '__ny_entry' not in plain_exports, (
            f'a hosted object is entered through main; exports: {sorted(plain_exports)}')
        checks += 1
        free, free_exports = emit_case('free',
                                  trivial, freestanding=True)
        assert '__ny_entry' in free_exports and 'main' not in free_exports, (
            'a freestanding object is entered through __ny_entry and defines no C main; '
            f'exports: {sorted(free_exports)}')
        checks += 1
        assert free <= runtime_abi, (
            'the freestanding entry must not widen the import surface; '
            f'unexpected: {sorted(free - runtime_abi)}')
        checks += 1

        # A symbol the consumer supplies. The declared name is the symbol, so
        # it must appear in the import surface exactly as written and nothing
        # else may arrive with it -- and a declaration nobody calls must add
        # no import at all, or every consumer would owe a definition for a
        # capability the program did not use.
        host_symbol = 'anomalous_probe_emit'
        declaration = ('module host_probe\n\n'
                       '@interop("host")\n'
                       f'fn {host_symbol}(message: text) -> i64\n'
                       'end fn\n\n')
        unused, _ = emit_case('host_unused',
                         declaration + 'fn main() -> i64 {\n    return 0;\n}\n',
                         freestanding=True)
        assert host_symbol not in unused, (
            'a host symbol that is never called must not be imported; '
            f'imports: {sorted(unused)}')
        checks += 1
        called, _ = emit_case('host_called',
                         declaration + 'fn main() -> i64 {\n'
                         '    let greeting: text = "from ny";\n'
                         f'    return {host_symbol}(greeting);\n'
                         '}\n',
                         freestanding=True)
        assert host_symbol in called, (
            'a called host symbol must be imported under exactly its declared '
            f'name; imports: {sorted(called)}')
        checks += 1
        assert called <= runtime_abi | {host_symbol}, (
            'reaching a host symbol must not widen the import surface '
            f'further; unexpected: {sorted(called - runtime_abi - {host_symbol})}')
        checks += 1
        assert not (called & concat_imports), (
            'a freestanding host call must not import hosted text helpers; '
            f'present: {sorted(called & concat_imports)}')
        checks += 1

        # A hosted text argument must be validated before crossing the
        # consumer's C boundary, including when it originates in a literal.
        hosted_call, _ = emit_case('host_counted',
            declaration + 'fn main() -> i64 {\n'
            '    let message: text = "A\\0B";\n'
            f'    return {host_symbol}(message);\n'
            '}\n')
        expected = {host_symbol, 'nyrt_text_literal', 'nyrt_text_c_str'}
        assert expected <= hosted_call <= runtime_abi | expected, sorted(hosted_call)
        checks += 1

        counted, _ = emit_case('counted',
            'fn main() -> i64 {\n'
            '    let message: text = "A\\0B";\n'
            '    println(message);\n'
            '    return message.len();\n'
            '}\n')
        expected = {'nyrt_text_literal', 'nyrt_write_stdout', 'nyrt_str_length'}
        assert expected <= counted <= runtime_abi | expected, sorted(counted)
        checks += 1

        # Exercise a real host call, too. strlen is bound by the JIT and
        # supplied by the system C library on every hosted profile tested
        # here (all have a 64-bit size_t). The VM has no link-time host.
        for name, message, status in (('plain', 'ab', 2), ('nul', r'ab\0tail', 1)):
            source = root / f'c_str_{name}.ny'
            source.write_text(
                '@interop("host")\nfn strlen(message: text) -> i64\nend fn\n'
                'fn main() -> i64\n'
                f'    return strlen("{message}")\n'
                'end fn\n', newline='\n')
            app = root / ('c_str.exe' if sys.platform == 'win32' else 'c_str')
            for flags in ([], ['--jit']):
                command = [args.compiler, '--quiet', '--no-stdlib', '--native',
                           *flags, '-o', app, source]
                result = subprocess.run(command, capture_output=True, timeout=60)
                if not flags:
                    assert result.returncode == 0, result
                    result = subprocess.run([app], capture_output=True, timeout=15)
                assert result.returncode == status and not result.stdout, result
                if name == 'nul':
                    assert b'external C string cannot contain NUL' in result.stderr, result
                else:
                    assert not result.stderr, result
                checks += 1

        # The region ABI cannot retain the literal's byte count. Refuse it
        # before writing a partial freestanding object.
        refused = root / 'refused.o'
        result = subprocess.run([args.assembler, '--unmanaged', '--freestanding',
                                 '-o', refused, root / 'counted.nil'],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        assert result.returncode == 1 and b'freestanding text ABI' in result.stderr, result
        assert not refused.exists()
        checks += 1

        # Where the object may be linked. The default small model puts every
        # address in a 32-bit absolute relocation, which a consumer placing
        # user code above 4 GiB cannot satisfy -- its link fails over the
        # string constants of a program that never asked to be low. The large
        # model removes them, and the first assertion keeps the second from
        # passing because the program had no addresses to materialize.
        relocation_checks = 0
        if profile == ('ELF', 'x86_64'):
            emit_case('small', concatenating, freestanding=True)
            small_absolutes = absolute_relocation_count(root / 'small.o')
            assert small_absolutes > 0, (
                'the default code model is expected to use 32-bit absolute '
                'relocations; this check would otherwise prove nothing')
            relocation_checks += 1
            emit_case('large', concatenating, freestanding=True, code_model='large')
            large_absolutes = absolute_relocation_count(root / 'large.o')
            assert large_absolutes == 0, (
                'an object emitted for the large code model must have no 32-bit '
                f'absolute relocations; found {large_absolutes}')
            relocation_checks += 1

        # The red zone is a separate decision from the entry shape: a target
        # whose interrupt entry switches stacks keeps it, a kernel-reentrant
        # one cannot. So it is its own option and is checked on its own.
        hosted_ir = root / 'hosted.ll'
        emit_case('hosted_ir', trivial, ir=hosted_ir)
        assert definitions_without_noredzone(hosted_ir), (
            'the red zone stays available unless it is turned off')
        checks += 1
        guarded_ir = root / 'guarded.ll'
        emit_case('guarded_ir', trivial,
             freestanding=True, no_red_zone=True, ir=guarded_ir)
        missing = definitions_without_noredzone(guarded_ir)
        assert not missing, (
            'every generated definition must carry noredzone when it is requested; '
            f'without it: {missing}')
        checks += 1

        expected_format = {'linux': 'ELF', 'win32': 'COFF', 'darwin': 'Mach-O'}.get(sys.platform)
        expected_architecture = {'x86_64': 'x86_64', 'amd64': 'x86_64',
                                 'arm64': 'arm64', 'aarch64': 'arm64'}.get(platform.machine().lower())
        assert profile == (expected_format, expected_architecture), (
            f'default object profile {profile} differs from host {(expected_format, expected_architecture)}')
        assert all(object_profile(path) == profile for path in root.glob('*.o')), (
            'object profile changed between native surface fixtures')

    print(f'Native symbol surface ({profile[0]} {profile[1]}): {checks} generic ABI/IR checks passed')
    if relocation_checks:
        print(f'ELF x86_64 small/large-model relocation checks: {relocation_checks} passed')
    else:
        print(f'Relocation coverage is limited to ELF x86_64; {profile[0]} {profile[1]} is outside that profile')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
