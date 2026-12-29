#!/usr/bin/env python3
"""Runs nil.std.game on a private virtual display: the shared core's checks,
then Ny and Matrix clients with a private audio provider in the strict VM and,
with LLVM, as native code.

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
    for name in ('compiler', 'interpreter', 'stdlib', 'core', 'source', 'ny-source',
                 'alsa-fixture', 'audio-source'):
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
        # Only the test processes see this library. Never use a host audio device.
        shutil.copyfile(args.alsa_fixture, root / 'libasound.so.2')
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
                           # Keep ALSA isolated even if a loader ignores the fixture.
                           'ALSA_CONFIG_PATH': str(root / 'no-sound.conf')}
            environment.pop('WAYLAND_DISPLAY', None)

            environment.pop('NIL_TEST_ALSA_FAIL', None)
            search = environment.get('LD_LIBRARY_PATH')
            game_env = {**environment, 'LD_LIBRARY_PATH': str(root) + (':' + search if search else '')}
            events = root / 'alsa.events'
            session = ['open', 'ready', 'drop', 'close']

            def run(*command, env=environment):
                return subprocess.run([str(part) for part in command], cwd=root, env=env, text=True,
                                      capture_output=True, timeout=60)

            def game(*command, expected_events=(), unavailable=False):
                events.write_text('')
                env = {**game_env, 'NIL_TEST_ALSA_FAIL': '1'} if unavailable else game_env
                result = run(*command, env=env)
                if result.returncode == 0:
                    actual = events.read_text().splitlines()
                    assert actual == list(expected_events), (command, actual, expected_events, result.stderr)
                return result

            core = game(args.core.resolve(), root, expected_events=['load', *session])
            print(core.stdout, core.stderr, sep='', end='')
            if core.returncode:
                return core.returncode
            compile_ = [args.compiler.resolve(), '--quiet', '--no-bundle', '--sdk-path', args.stdlib.resolve()]
            routes = [('interpreter', [], [args.interpreter.resolve(), '--no-ai', '--strict-bounds'])]
            if args.llvm == 'ON':
                routes.append(('native', ['--native'], []))
            for source, expected in ((args.source, EXPECTED), (args.ny_source, '3\n1\n'),
                                     (args.audio_source, '1\n1\n')):
                for route, flags, prefix in routes:
                    artifact = root / (source.stem + '-' + route)
                    built = run(*compile_, *flags, '-o', artifact, source.resolve())
                    assert built.returncode == 0, built.stdout + built.stderr
                    if source == args.audio_source:
                        # A load and invalid volume alone stay silent. Repeated valid
                        # calls share one device attempt until the window reopens.
                        command = [*prefix, artifact] + (['--'] if prefix else [])
                        results = [game(*command, 'reject'),
                                   game(*command, 'play', expected_events=['load', *session, *session]),
                                   game(*command, 'play', unavailable=True, expected_events=['load', 'open', 'open'])]
                    else:
                        results = [game(*prefix, artifact)]
                    for result in results:
                        assert result.returncode == 0 and result.stdout == expected, (source.name, route, result)
                    print(f'{source.name}: {route} passed')
        finally:
            display.terminate()
            display.wait()
    return 0


if __name__ == '__main__':
    sys.exit(main())
