#!/usr/bin/env python3
"""Check target selection, portable NIL and relocatable objects without running foreign code."""

import argparse
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

from native_symbol_surface import object_profile


PROJECT_FORMATS = {
    'android/arm64': 'ELF',
    'android/x86_64': 'ELF',
    'ios/arm64': 'Mach-O',
    'windows/x86_64': 'COFF',
    'windows-gnu/x86_64': 'COFF',
    'linux/x86_64': 'ELF',
    'macos/arm64': 'Mach-O',
    'macos/x86_64': 'Mach-O',
    'anomalous/x86_64': 'ELF',
}


# Check additional slices through the compiler directly without repeating
# project graph preparation and cache fingerprinting for every alias.
FORMATS = {
    **PROJECT_FORMATS,
    'ios/x86_64': 'Mach-O',
    'ios-simulator/arm64': 'Mach-O',
    'ios-simulator/x86_64': 'Mach-O',
    'linux/arm64': 'ELF',
    'windows/arm64': 'COFF',
}


def source_target(target):
    return 'ios-simulator/x86_64' if target == 'ios/x86_64' else target


def marker(target):
    return 'nil-slice-' + source_target(target).replace('/', '-')


def program(language):
    """One unchanged file for every target, so selecting only the host cannot pass."""
    ny = language == 'ny'
    lines = ['module portable', 'fn main() -> i32'] if ny else [
        'book portable', 'main returns override integer begin paragraph']
    for target in sorted(set(map(source_target, FORMATS))):
        system, cpu = target.split('/')
        tag = marker(target)
        condition = f'cfg(platform = "{system}") and cfg(arch = "{cpu}")'
        if system == 'windows':
            condition += ' and not cfg(platform = "windows-gnu")'
        elif system == 'windows-gnu':
            condition += ' and cfg(platform = "windows")'
        elif system == 'ios':
            condition += ' and not cfg(platform = "ios-simulator")'
        elif system == 'ios-simulator':
            condition += ' and cfg(platform = "ios")'
        lines.extend(['@if ' + condition,
                      '@message ' + tag, f'println("{tag}")' if ny else f'say "{tag}"', '@endif'])
    lines.extend(['@if cfg(feature = "extra")',
                  'println("extra-slice")' if ny else 'say "extra-slice"', '@endif'])
    lines.extend(['return 0', 'end fn'] if ny else ['give 0', 'end paragraph'])
    return '\n'.join(lines) + '\n'


def state_path(output):
    return output.parent / '.nilbuild' / (output.name + '.nildata')


def cache_key(output):
    state = state_path(output).read_text(encoding='utf-8')
    [key] = re.findall(r'^\s*key is "([^"]+)"', state, re.MULTILINE)
    return key


def apple_platform(data):
    # arm64 alone cannot distinguish macOS, iOS and the iOS simulator.
    count, length = struct.unpack_from('<II', data, 16)
    offset = 32
    platforms = []
    for _ in range(count):
        command, size = struct.unpack_from('<II', data, offset)
        assert size >= 8 and offset + size <= 32 + length
        if command == 0x32:  # LC_BUILD_VERSION
            assert size >= 24
            platforms.append(struct.unpack_from('<I', data, offset + 8)[0])
        offset += size
    assert offset == 32 + length and len(platforms) == 1, platforms
    return platforms[0]


def check_object(path, target, extra=False):
    # Distinct OS selections can have identical format and CPU. Check which
    # branch made it into the object independently of its advertised triple.
    assert object_profile(path) == (FORMATS[target], target.split('/')[1]), (target, path)
    data = path.read_bytes()
    assert {tag for tag in map(marker, FORMATS) if tag.encode() in data} == {marker(target)}, (target, path)
    assert (b'extra-slice' in data) == extra, (target, path)
    if FORMATS[target] == 'Mach-O':
        system = source_target(target).split('/')[0]
        assert apple_platform(data) == {'macos': 1, 'ios': 2, 'ios-simulator': 7}[system], target
    if target == 'anomalous/x86_64':
        assert b'__ny_entry' in data, path


def graph(tag):
    from hive import fn, show, unit

    @fn
    def main() -> 'i32':
        show(tag)
        return 0

    return unit(main)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('compiler', 'builder', 'interpreter', 'linker', 'runtime'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    parser.add_argument('--sdk', type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    linker = args.linker.resolve(strict=True)
    runtime = args.runtime.resolve(strict=True)
    sdk = args.sdk.resolve(strict=True)
    sys.path.insert(0, str(sdk / 'hive.zip' if (sdk / 'hive.zip').is_file() else sdk))
    # Every project build fingerprints the Darwin shared cache. Exercise one
    # project slice there and keep direct code generation for every profile.
    darwin = sys.platform == 'darwin'
    projects = ('macos/arm64',) if darwin else tuple(PROJECT_FORMATS)
    cc, builder, vm = (p.resolve(strict=True) for p in (args.compiler, args.builder, args.interpreter))
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('NIL_', 'NY_'))}
    with tempfile.TemporaryDirectory(prefix='nil platform builds ') as temp:
        work = Path(temp).resolve()

        def run(*command, reject=False):
            result = subprocess.run(command, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                    text=True, capture_output=True, timeout=300 if darwin else 120)
            assert (result.returncode > 0 if reject else result.returncode == 0), (
                result.args, result.returncode, result.stderr[:1200], result.stdout[:500])
            return result

        inventory = json.loads(run(cc, '--list-targets').stdout)
        assert inventory['schema'] == 'nil.targets.v1', inventory
        assert inventory['host'] == run(cc, '--print-target').stdout.strip(), inventory
        rows = {r['name']: r for r in inventory['targets']}
        assert len(rows) == len(inventory['targets']) and FORMATS.keys() <= rows.keys(), inventory
        for target, fmt in FORMATS.items():
            row = rows[target]
            assert row['format'] == fmt and type(row['object']) is bool, row
            assert row['entry'] == ('__ny_entry' if target.startswith('anomalous/') else 'main'), row
            triple = row['triple']
            cpus = ('arm64', 'aarch64') if target.endswith('/arm64') else ('x86_64',)
            assert triple.split('-')[0] in cpus and '-' in triple, row
        available = [t for t in FORMATS if rows[t]['object']]
        if args.llvm == 'OFF':
            assert not any(row['object'] for row in rows.values()), inventory
        elif inventory['host'] in FORMATS:
            assert inventory['host'] in available, inventory

        def check_host_object(path, target):
            if target != inventory['host']:
                return
            executable = work / ('host.exe' if os.name == 'nt' else 'host')
            run(linker, '--runtime', runtime, '-o', executable, path)
            result = run(executable)
            assert result.stdout == marker(target) + '\n' and not result.stderr, result

        def project(command, *flags, reject=False):
            return run(builder, command, '--compiler', cc, *flags, reject=reject)

        def check_nil(output, target, extra=False):
            # Only portable NIL runs here. Foreign applications and devices
            # require their own separate acceptance runs.
            executed = run(vm, '--no-ai', '--strict-bounds', output)
            text = marker(target) + '\n' + ('extra-slice\n' if extra else '')
            assert executed.stdout == text and not executed.stderr, (target, executed)

        def target_build(target, obj=False, *, alias=None, cached=False, extra=False, scalar=False):
            flags = ['--target', 'object'] if obj else ['--no-bundle']
            if scalar:
                flags.append('--general-regs-only')
            if extra:
                flags.append('--cfg-feature=extra')
            result = project('build', '--cfg-target=' + (alias or target), *flags)
            assert ('up to date:' in result.stderr) == cached, (target, result)
            [line] = result.stdout.splitlines()
            output = (work / line).resolve(strict=True)
            suffix = ('.obj' if FORMATS[target] == 'COFF' else '.o') if obj else '.nil'
            expected = work / 'out' / target.replace('/', '-') / ('sample' + suffix)
            assert output == expected, (target, output, expected)
            if obj:
                check_object(output, target, extra)
            else:
                check_nil(output, target, extra)
            return output

        graph_source = work / 'entry.hvb'
        for target in FORMATS:
            graph_source.write_bytes(graph(marker(target)))
            flag = '--cfg-target=' + target
            run(cc, '--quiet', '--no-stdlib', '--no-bundle', flag, '-o', work / 'graph.nil', graph_source)
            check_nil(work / 'graph.nil', target)
            if target in available:
                output = work / 'graph.o'
                run(cc, '--quiet', '--no-stdlib', '--emit-object', flag, '-o', output, graph_source)
                check_object(output, target)
                check_host_object(output, target)

        for language in ('ny', 'matrix'):
            work = Path(temp).resolve() / language
            work.mkdir()
            source = work / ('portable.' + language)
            source.write_text(program(language), encoding='utf-8')
            project_file = work / 'nil.project.json'
            project_file.write_text(json.dumps({'schema': 'nil.project.v1', 'name': 'sample',
                                                'entry': source.name, 'outputDirectory': 'out'}),
                                    encoding='utf-8')
            saved = {}
            for target in FORMATS:
                selection = '--cfg-target=' + target
                if target in projects:
                    checked = json.loads(project('check', selection, '--format', 'json').stdout)
                    notes = [d['message'] for d in checked['diagnostics'] if d['severity'] == 'note']
                    assert checked['success'] and notes == [marker(target)], (target, checked['diagnostics'])
                    output = target_build(target)
                    saved[output] = output.read_bytes()
                else:
                    output = work / 'direct.nil'
                    run(cc, '--quiet', '--no-bundle', selection, '-o', output, source)
                    check_nil(output, target)
                if target in available:
                    direct = work / ('direct.obj' if FORMATS[target] == 'COFF' else 'direct.o')
                    run(cc, '--quiet', '--emit-object', selection, '-o', direct, source)
                    check_object(direct, target)
                    check_host_object(direct, target)
                    if target in projects:
                        obj = target_build(target, obj=True)
                        saved[obj] = obj.read_bytes()

            # Selecting another platform or another packaging mode must leave
            # the previous results available. Aliases share the canonical key.
            assert all(path.read_bytes() == data for path, data in saved.items()), saved.keys()
            assert len({cache_key(path) for path in saved}) == len(saved), saved.keys()
            target = next((t for t in projects if t in available), projects[0])
            alias = target.replace('/arm64', '/aarch64').replace('/x86_64', '/amd64')
            for obj in ([False, True] if target in available else [False]):
                prior = target_build(target, obj, alias=alias, cached=True)
                prior_key = cache_key(prior)
                if darwin:
                    continue
                changed = target_build(target, obj, extra=True)
                assert cache_key(changed) != prior_key
                target_build(target, obj, extra=True, cached=True)
                assert cache_key(target_build(target, obj)) == prior_key

            if 'anomalous/x86_64' in available and not darwin:
                vessel = 'anomalous/x86_64'
                output = target_build(vessel, obj=True, cached=True)
                ordinary = cache_key(output)
                target_build(vessel, obj=True, scalar=True)
                assert cache_key(output) != ordinary
                target_build(vessel, obj=True, scalar=True, cached=True)
                assert cache_key(target_build(vessel, obj=True)) == ordinary

            # A failed recheck must not publish over the last good project.
            selection = '--cfg-target=' + target
            source.write_text('@error incomplete input\n' + program(language), encoding='utf-8')
            outputs = [*saved, *map(state_path, saved)]
            before = {path: path.read_bytes() for path in outputs}
            modes = [['--no-bundle']]
            if target in available:
                modes.append(['--target', 'object'])
            for flags in modes:
                failed = project('build', selection, *flags, reject=True)
                assert 'incomplete input' in failed.stderr, failed
                assert all(path.read_bytes() == data for path, data in before.items()), before.keys()
            source.write_text(program(language), encoding='utf-8')

        # A failing project reference must be checked with the selected
        # platform. Success should still report the root project's analysis.
        dependency = work / 'dependency.ny'
        dependency.write_text('@if cfg(platform = "ios")\n@error incomplete dependency\n@endif\n'
                              'fn main() -> i32\nreturn 0\nend fn\n', encoding='utf-8')
        (work / 'dependency.json').write_text(json.dumps(
            {'schema': 'nil.project.v1', 'name': 'dependency', 'entry': dependency.name}), encoding='utf-8')
        manifest = json.loads(project_file.read_text(encoding='utf-8'))
        project_file.write_text(json.dumps(dict(manifest, projectReferences=['dependency.json'])),
                                encoding='utf-8')
        failed = json.loads(project('check', '--cfg-target=ios/arm64', '--format', 'json', reject=True).stdout)
        assert not failed['success'] and 'incomplete dependency' in str(failed['diagnostics']), failed
        passed = json.loads(project('check', '--cfg-target=android/arm64', '--format', 'json').stdout)
        assert passed['success'] and Path(passed['source']).name == source.name, passed
        project_file.write_text(json.dumps(manifest), encoding='utf-8')

        # Preserve source inputs and previously built artifacts on error.
        selection = '--cfg-target=' + (available[0] if available else 'linux/x86_64')
        if available:
            original = source.read_bytes()
            run(cc, '--emit-object', selection, '-o', source, source, reject=True)
            assert source.read_bytes() == original
            run(cc, '--emit-object', selection, source, reject=True)
            fragment = work / 'branch.inc'
            fragment.write_bytes(original)
            source.write_text('@include "branch.inc"\n', encoding='utf-8')
            run(cc, '--emit-object', selection, '-o', work / 'included.o', source)
            refused = run(cc, '--emit-object', selection, '-o', fragment, source, reject=True)
            assert 'destination is a source input' in refused.stderr
            assert fragment.read_bytes() == original
            source.write_bytes(original)
        output = work / 'prior.o'
        output.write_bytes(b'previous artifact')
        run(cc, '--emit-object', '--general-regs-only', '--cfg-target=linux/x86_64',
            '-o', output, source, reject=True)
        assert output.read_bytes() == b'previous artifact'
        project('build', '--target', 'object', '--cfg-target=linux/x86_64', '--general-regs-only', reject=True)
        project('build', '--no-bundle', '--cfg-target=anomalous/x86_64', '--general-regs-only', reject=True)
        for flags in ([], [selection, selection], ['--cfg-target=linux/not-a-cpu'],
                      ['--cfg-target=wasi/wasm32'], [selection, '--emit-object'],
                      [selection, '--native'], [selection, '--bundle'], [selection, '--no-bundle'],
                      [selection, '--no-typecheck'], [selection, '--faults'],
                      [selection, '--emit-binary-nil'], [selection, '--emit-library']):
            run(cc, '--emit-object', *flags, '-o', output, source, reject=True)
            assert output.read_bytes() == b'previous artifact', flags
        for missing in (t for t in FORMATS if t not in available):
            flag = '--cfg-target=' + missing
            run(cc, '--emit-object', flag, '-o', output, source, reject=True)
            assert output.read_bytes() == b'previous artifact', missing
            project('build', '--target', 'object', flag, reject=True)
            directory = work / 'out' / missing.replace('/', '-')
            assert not any((directory / name).exists() for name in ('sample.obj', 'sample.o')), missing
        run(cc, '--list-targets', source, reject=True)
        project('check', selection, '--target', 'object', reject=True)
        project('build', '--no-bundle', selection, '--interpreter', vm, reject=True)
        for flags in ([selection], [selection, '--target', 'native'], [selection, '--target', 'all'],
                      ['--target', 'object'], ['--target', 'object', selection, '--no-bundle'],
                      [selection, selection, '--no-bundle'], ['--cfg-target=ios/not-a-cpu', '--no-bundle']):
            project('build', *flags, reject=True)

    print(f'Ny, Matrix and Hivemind exercised {len(FORMATS)} portable targets and '
          f'{len(available)} object targets (LLVM {args.llvm})')


if __name__ == '__main__':
    main()
