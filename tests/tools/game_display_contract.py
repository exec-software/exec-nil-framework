#!/usr/bin/env python3
"""Runs nil.std.game on a private virtual display: the shared core's checks,
then a Matrix game and a Ny game in the interpreter and, with LLVM, as native code.

Exit code 77 means this computer lacks a virtual display or graphics driver.
"""
import argparse
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

EXPECTED = """\
1
4 3 2 3
game: cannot find the file 'missing.wav'
20
1
1
game: there is no key named 'banana'
ok true
ok true
game: that is not a loaded picture, sound or font
ok true
game: the window is closed or belongs to another program
"""


def png(width, height):
    rows = b''.join(b'\0' + bytes((200, 100, 50, 255)) * width for _ in range(height))
    chunks = ((b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)), (b'IDAT', zlib.compress(rows)), (b'IEND', b''))
    return b'\x89PNG\r\n\x1a\n' + b''.join(
        struct.pack('>I', len(body)) + name + body + struct.pack('>I', zlib.crc32(name + body)) for name, body in chunks)


def main():
    parser = argparse.ArgumentParser()
    for name in ('compiler', 'interpreter', 'stdlib', 'core', 'source', 'ny-source'):
        parser.add_argument('--' + name, type=pathlib.Path, required=True)
    parser.add_argument('--llvm', default='OFF')
    args = parser.parse_args()
    server = shutil.which('Xvfb')
    if not server:
        print('Xvfb is not installed')
        return 77
    with tempfile.TemporaryDirectory(prefix='nil-game-') as directory:
        root = pathlib.Path(directory)
        (root / 'picture.png').write_bytes(png(4, 3))
        reading, writing = os.pipe()
        # Closing the only game window disconnects the last X client. Keep the
        # server ready for the immediate reopen and the later route processes.
        display = subprocess.Popen([server, '-displayfd', str(writing), '-noreset',
                                    '-screen', '0', '800x600x24', '-nolisten', 'tcp'],
                                   pass_fds=[writing], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(writing)
        try:
            with os.fdopen(reading) as answer:
                number = answer.readline().strip()
            assert number, 'the virtual display did not start'
            environment = {**os.environ, 'DISPLAY': ':' + number, 'EGL_LOG_LEVEL': 'fatal', 'LIBGL_ALWAYS_SOFTWARE': '1',
                           # No sound device, and no sound on a developer's computer.
                           'ALSA_CONFIG_PATH': str(root / 'no-sound.conf')}
            environment.pop('WAYLAND_DISPLAY', None)

            def run(*command, **options):
                return subprocess.run([str(part) for part in command], cwd=root, env=environment, text=True,
                                      capture_output=True, timeout=60, **options)

            core = run(args.core.resolve(), root)
            print(core.stdout, core.stderr, sep='', end='')
            if core.returncode:
                return core.returncode
            compile_ = [args.compiler.resolve(), '--quiet', '--no-bundle', '--sdk-path', args.stdlib.resolve()]
            routes = [('interpreter', [], [args.interpreter.resolve(), '--no-ai'])]
            if args.llvm == 'ON':
                routes.append(('native', ['--native'], []))
            for source, expected in ((args.source, EXPECTED), (args.ny_source, '3\n1\n')):
                for route, flags, prefix in routes:
                    artifact = root / (source.suffix[1:] + '-' + route)
                    built = run(*compile_, *flags, '-o', artifact, source.resolve())
                    assert built.returncode == 0, built.stdout + built.stderr
                    result = run(*prefix, artifact)
                    assert result.returncode == 0 and result.stdout == expected, (source.name, route, result)
                    print(f'{source.name}: {route} passed')
        finally:
            display.terminate()
            display.wait()
    return 0


if __name__ == '__main__':
    sys.exit(main())
