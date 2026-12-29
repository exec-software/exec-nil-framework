#!/usr/bin/env python3
"""Check WebView navigation, link requests, approved downloads and profile mounts."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', required=True, type=Path)
    parser.add_argument('--interpreter', required=True, type=Path)
    parser.add_argument('--provider', required=True, type=Path)
    parser.add_argument('--legacy-provider', required=True, type=Path)
    parser.add_argument('--xvfb', type=Path)
    parser.add_argument('--assembler', required=True, type=Path)
    parser.add_argument('--llvm', required=True, choices=('ON', 'OFF'))
    args = parser.parse_args()
    compiler, interpreter = args.compiler.resolve(), args.interpreter.resolve()
    assembler = args.assembler.resolve()
    environment = {k: v for k, v in os.environ.items() if not k.startswith(('NIL_', 'NY_'))}
    checks = 0
    with tempfile.TemporaryDirectory(prefix='nil-webview-abi-') as directory:
        work = Path(directory)
        base = [compiler, '--quiet', '--sdk-path', ROOT/'nilstd/src']

        def run(command, status=0, *, env=environment):
            nonlocal checks
            result = subprocess.run(list(map(str, command)), cwd=work, env=env,
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
            assert result.returncode == status, (result.returncode, result.stdout, result.stderr)
            checks += 1
            return result

        imported = 'import nil.std.core.result\n'
        entry = 'fn main() -> i32\n return 0\nend fn\n'
        download = ('@intrinsic("webview.v1.download")\n'
                    'fn download(handle:i64,command:i64,transfer:i64,path:text) -> Result<text,text>\n')
        invalid = {
            'unknown': ('@intrinsic("webview.v1.unknown")\nfn provider() -> bool\n', 'Unknown WebView intrinsic'),
            'arity': (imported+'@intrinsic("webview.v1.configure")\nfn provider() -> Result<i64,text>\n', 'exact WebView ABI'),
            'width': (imported+'@intrinsic("webview.v1.show")\nfn provider(handle:i32) -> Result<i64,text>\n', 'exact WebView ABI'),
            'mount-width': (imported+'@intrinsic("webview.v1.mount")\nfn provider(handle:i32) -> Result<i64,text>\n', 'exact WebView ABI'),
            'profile-arity': (imported+'@intrinsic("webview.v1.mount_profile")\nfn provider(parent:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'profile-parent': (imported+'@intrinsic("webview.v1.mount_profile")\nfn provider(parent:i32,directory:text) -> Result<i64,text>\n', 'exact WebView ABI'),
            'profile-directory': (imported+'@intrinsic("webview.v1.mount_profile")\nfn provider(parent:i64,directory:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'profile-result': (imported+'@intrinsic("webview.v1.mount_profile")\nfn provider(parent:i64,directory:text) -> Result<text,text>\n', 'exact WebView ABI'),
            'browser-handle': (imported+'@intrinsic("webview.v1.browser")\nfn provider(handle:i32,command:i64) -> Result<text,text>\n', 'exact WebView ABI'),
            'browser-command': (imported+'@intrinsic("webview.v1.browser")\nfn provider(handle:i64,command:i32) -> Result<text,text>\n', 'exact WebView ABI'),
            'browser-result': (imported+'@intrinsic("webview.v1.browser")\nfn provider(handle:i64,command:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'number-result': (imported+'@intrinsic("webview.v1.poll")\nfn provider(handle:i64) -> Result<bool,text>\n', 'exact WebView ABI'),
            'text-result': (imported+'@intrinsic("webview.v1.event_text")\nfn provider(handle:i64,field:text) -> Result<i64,text>\n', 'exact WebView ABI'),
            'error-payload': (imported+'@intrinsic("webview.v1.show")\nfn provider(handle:i64) -> Result<i64,i64>\n', 'exact WebView ABI'),
            'reference': (imported+'@intrinsic("webview.v1.show")\nfn provider(ref handle:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'default': (imported+'@intrinsic("webview.v1.show")\nfn provider(handle:i64=0) -> Result<i64,text>\n', 'exact WebView ABI'),
            'variadic': (imported+'@intrinsic("webview.v1.show")\nfn provider(..handles:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'generic': (imported+'@intrinsic("webview.v1.show")\nfn provider<T>(handle:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'impostor': ('''module impostor
enum Result<T,E>
 Ok(T)
 Error(E)
end enum
@intrinsic("webview.v1.show")
fn provider(handle:i64) -> Result<i64,text>
''', 'exact WebView ABI'),
        }
        for name, original, replacement in (
            ('arity', ',path:text', ''),
            ('handle', 'handle:i64', 'handle:i32'),
            ('command', 'command:i64', 'command:i32'),
            ('transfer', 'transfer:i64', 'transfer:i32'),
            ('path', 'path:text', 'path:i64'),
            ('result', 'Result<text,text>', 'Result<i64,text>'),
            ('error', 'Result<text,text>', 'Result<text,i64>'),
        ):
            malformed = download.replace(original, replacement)
            invalid['download-' + name] = (imported + malformed, 'exact WebView ABI')
        for name, (declaration, diagnostic) in invalid.items():
            source, output = work/(name+'.ny'), work/(name+'.nil')
            source.write_bytes((declaration+entry).encode('utf-8'))
            output.write_bytes(b'previous artifact')
            result = run([*base, '--no-bundle', '-o', output, source], 1)
            assert diagnostic in result.stderr
            assert output.read_bytes() == b'previous artifact'

        for name, declaration, expression in (
            ('arity', imported+'@intrinsic("webview.v1.configure")\nfn provider() -> Result<i64,text>\n', 'provider()'),
            ('return', '@intrinsic("webview.v1.poll")\nfn provider(handle:i64) -> i64\n', 'provider(0)'),
            ('browser', imported+'@intrinsic("webview.v1.browser")\nfn provider(handle:i64,command:i32) -> Result<text,text>\n', 'provider(0,1)'),
            ('download', imported + download.replace('transfer:i64', 'transfer:i32'),
             'download(0,2,0,"")'),
            ('profile', imported+'@intrinsic("webview.v1.mount_profile")\nfn provider(parent:i64,directory:i64) -> Result<i64,text>\n', 'provider(0,1)'),
        ):
            source, output = work/('unchecked-'+name+'.ny'), work/('unchecked-'+name+'.nil')
            source.write_bytes((declaration+'fn main() -> i32\n let value = '+expression+'\n return 0\nend fn\n').encode('utf-8'))
            run([*base, '--no-typecheck', '--no-bundle', '-o', output, source])
            result = run([interpreter, '--no-ai', output], 1)
            assert 'WebView ABI' in result.stderr
            if args.llvm == 'ON':
                obj = work/'invalid.o'
                obj.write_bytes(b'previous artifact')
                result = run([assembler, '-o', obj, output], 1)
                assert 'WebView ABI' in result.stderr and obj.read_bytes() == b'previous artifact'
                for flags in ([], ['--jit']):
                    output.write_bytes(b'previous artifact')
                    result = run([*base, '--no-typecheck', '--native', *flags, '-o', output, source], 1)
                    assert 'WebView ABI' in result.stderr
                    assert output.read_bytes() == b'previous artifact'

        bridge = imported + download + '''@intrinsic("webview.v1.configure")
fn configure(path:text) -> Result<i64,text>
@intrinsic("webview.v1.mount_profile")
fn mount_profile(parent:i64,directory:text) -> Result<i64,text>
@intrinsic("webview.v1.window")
fn open_view(title:text,width:i64,height:i64) -> Result<i64,text>
@intrinsic("webview.v1.show")
fn show_view(handle:i64) -> Result<i64,text>
@intrinsic("webview.v1.browser")
fn browser(handle:i64,command:i64) -> Result<text,text>
'''
        # Exercise the public symbol via an absolute path to the synthetic peer.
        # The VM, native runtime and JIT must agree on string results.
        navigation = ''
        expected = ('checked WebView configuration failure\nchecked WebView mount failure\n'
                    'checked WebView profile failure\n'
                    'checked WebView event failure\nchecked WebView browser failure\n'
                    'checked WebView download failure\n')
        if sys.platform.startswith('linux'):
            navigation = '''
 let configured = configure("BROWSER_PROVIDER").unwrap()
 match mount_profile(0,"")
  Result.Ok(value) -> return 14
  Result.Error(message) -> println(message)
 end match
 match mount_profile(0,"relative/profile")
  Result.Ok(value) -> return 15
  Result.Error(message) -> println(message)
 end match
 let handle = open_view("browser",640,480).unwrap()
 println(browser(handle,1).unwrap())
 println(browser(handle,6).unwrap())
 let accepted = navigate(handle,"https://example.test/").unwrap()
 println(browser(handle,9).unwrap())
 println(browser(handle,8).unwrap())
 match browser(handle,12)
  Result.Ok(value) -> return 12
  Result.Error(message) -> println("invalid command rejected")
 end match
 if browser(handle,11).is_ok() then return 23 end if
 if browser(handle,10).unwrap() != "1" then return 24 end if
 if browser(handle,11).unwrap() != "" then return 25 end if
 let requested = simulate(handle,"offer-links").unwrap()
 let first_link = browser(handle,11).unwrap()
 # The existing queue still contains the original document's commit.
 println(browser(handle,8).unwrap())
 let second_link = browser(handle,11).unwrap()
 if browser(handle,11).unwrap() != "" then return 26 end if
 if browser(handle,9).unwrap() != "https://example.test/" then return 27 end if
 println(first_link)
 println(second_link)
 if download(handle,1,0,"").unwrap() != "" then return 17 end if
 # An invalid poll must not consume the pending event.
 match download(handle,2,41,"")
  Result.Ok(value) -> return 18
  Result.Error(message) -> println(message)
 end match
 let offered = download(handle,2,0,"").unwrap()
 if download(handle,2,0,"").unwrap() != "" then return 19 end if
 println(offered)
 # A refused path leaves the transfer available for explicit approval.
 match download(handle,3,41,"relative")
  Result.Ok(value) -> return 20
  Result.Error(message) -> println(message)
 end match
 if download(handle,3,41,"/tmp/nil download-π").unwrap() != "" then return 21 end if
 if download(handle,4,42,"").unwrap() != "" then return 22 end if
 println("download commands passed")
 let malformed = simulate(handle,"file-link").unwrap()
 if browser(handle,11).is_ok() then return 28 end if
 if show_view(handle).is_ok() then return 29 end if
 println("malformed link latched")
'''.replace('"BROWSER_PROVIDER"', json.dumps(str(args.provider.resolve()), ensure_ascii=False))
            expected += 'webview: profile directory must be absolute UTF-8 without NUL\n' * 2
            expected += '1\n0\nhttps://example.test/\n1https://example.test/\ninvalid command rejected\n'
            expected += ('3https://example.test/\nhttps://links.test/one?x=1#part\n'
                         'HtTp://links.test:8080/two\n')
            expected += ('webview: download enable and poll require zero transfer and empty path\n'
                         '{"id":41}\n'
                         'webview: download acceptance requires a positive transfer and '
                         'an absolute UTF-8 path without NUL\n'
                         'download commands passed\nmalformed link latched\n')
        checked = bridge+'''@intrinsic("webview.v1.navigate")
fn navigate(handle:i64,url:text) -> Result<i64,text>
@intrinsic("webview.v1.evaluate_function")
fn simulate(handle:i64,body:text) -> Result<i64,text>
@intrinsic("webview.v1.mount")
fn mount(parent:i64) -> Result<i64,text>
@intrinsic("webview.v1.event_text")
fn event_text(snapshot:i64,field:text) -> Result<text,text>
fn main() -> i32
 match configure("relative-provider")
  Result.Ok(value) -> return 8
  Result.Error(message) -> println("checked WebView configuration failure")
 end match
 match mount(0)
  Result.Ok(value) -> return 10
  Result.Error(message) -> println("checked WebView mount failure")
 end match
 match mount_profile(0,"/tmp/profile")
  Result.Ok(value) -> return 13
  Result.Error(message) -> println("checked WebView profile failure")
 end match
 match event_text(0,"payload_json")
  Result.Ok(value) -> return 9
  Result.Error(message) -> println("checked WebView event failure")
 end match
 match browser(0,1)
  Result.Ok(value) -> return 11
  Result.Error(message) -> println("checked WebView browser failure")
 end match
 match download(0,1,0,"")
  Result.Ok(value) -> return 16
  Result.Error(message) -> println("checked WebView download failure")
 end match
''' + navigation + '''
 return 0
end fn
'''

        def execute(command, display):
            if not display:
                return run(command)
            from ui_display_contract import isolated_display, session_command
            # Each application owns a fresh display, including JIT execution.
            with isolated_display(args.xvfb) as env:
                env = {k: v for k, v in env.items() if not k.startswith(('NIL_', 'NY_'))}
                env['G_DEBUG'] = 'fatal-criticals'
                # Xvfb has no accelerated DRI device. Keep toolkit diagnostics fatal.
                env.update(LIBGL_ALWAYS_SOFTWARE='1', EGL_LOG_LEVEL='fatal')
                return run([*session_command(work), *command], env=env)

        def exercise(name, program, expected_output, *, display=False):
            source = work/(name+'.ny')
            source.write_bytes(program.encode('utf-8'))
            for route in ['text', 'binary', 'bundle'] + (['native', 'jit'] if args.llvm == 'ON' else []):
                output = work/(name+'-'+route)
                flags = (['--native', '--jit'] if route == 'jit' else ['--native'] if route == 'native'
                         else [] if route == 'bundle' else ['--no-bundle'])
                if route == 'binary': flags += ['--emit-binary-nil']
                result = execute([*base, *flags, '-o', output, source], display and route == 'jit')
                if route != 'jit':
                    executable = output.with_suffix('.exe') if os.name == 'nt' and route in ('native', 'bundle') else output
                    command = [interpreter, '--no-ai', output] if route in ('text', 'binary') else [executable]
                    result = execute(command, display)
                assert result.stdout == expected_output, (name, route, result.stdout, result.stderr)
                assert not result.stderr, (name, route, result.stderr)
                if route in ('text', 'binary'):
                    strict = execute([interpreter, '--no-ai', '--strict-bounds', output], display)
                    assert strict.stdout == expected_output and not strict.stderr, (
                        name, route, 'strict', strict.stdout, strict.stderr)
                if name == 'checked' and args.llvm == 'ON' and route in ('text', 'binary'):
                    obj, ir = work/(route+'.o'), work/(route+'.ll')
                    run([assembler, '-o', obj, '--emit-llvm', ir, output])
                    listing = ir.read_text()
                    assert obj.stat().st_size and 'call i32 @nyrt_webview_v1_browser(' in listing
                    assert 'call i32 @nyrt_webview_v1_mount_profile(' in listing
                    assert 'call i32 @nyrt_webview_v1_download(' in listing

        exercise('checked', checked, expected)
        if sys.platform.startswith('linux'):
            # A legacy provider can still configure. No fallback to an ephemeral mount.
            legacy = bridge+'''fn main() -> i32
 let configured = configure("LEGACY_PROVIDER").unwrap()
 match mount_profile(0,"/tmp/profile")
  Result.Ok(value) -> return 1
  Result.Error(message) -> println(message)
 end match
 let handle = open_view("legacy",640,480).unwrap()
 match download(handle,1,0,"")
  Result.Ok(value) -> return 2
  Result.Error(message) -> println(message)
 end match
 if browser(handle,1).unwrap() != "1" then return 4 end if
 match browser(handle,10)
  Result.Ok(value) -> return 5
  Result.Error(message) -> println(message)
 end match
 match browser(handle,11)
  Result.Ok(value) -> return 6
  Result.Error(message) -> println(message)
 end match
 if browser(handle,6).unwrap() != "0" then return 7 end if
 if show_view(handle).unwrap() != 1 then return 3 end if
 println("legacy window usable")
 return 0
end fn
'''.replace('"LEGACY_PROVIDER"', json.dumps(str(args.legacy_provider.resolve()), ensure_ascii=False))
            exercise('legacy', legacy,
                     'webview: this provider does not support GTK4 website profiles\n'
                     'webview: this provider does not support approved downloads\n'
                     'webview: synthetic browser does not support links\n'
                     'webview: synthetic browser does not support links\n'
                     'legacy window usable\n')
            if not args.xvfb or not args.xvfb.is_file() or not shutil.which('xauth'):
                print('Profile display checks need Xvfb and xauth')
            else:
                try:
                    ctypes.CDLL('libgtk-4.so.1')
                except OSError as error:
                    print(f'Profile display checks need GTK4: {error}')
                else:
                    mounted = bridge+'''@intrinsic("ui.v1.window")
fn ui_window(title:text,width:i64,height:i64) -> Result<i64,text>
@intrinsic("ui.v1.widget")
fn ui_widget(kind:text,parent:i64,label:text) -> Result<i64,text>
@intrinsic("ui.v1.close")
fn ui_close(handle:i64) -> Result<i64,text>
@intrinsic("webview.v1.mount")
fn mount(parent:i64) -> Result<i64,text>
@intrinsic("webview.v1.close")
fn close_view(handle:i64) -> Result<i64,text>
fn main() -> i32
 let configured = configure("BROWSER_PROVIDER").unwrap()
 let host = ui_window("profile fixture",480,320).unwrap()
 let slot = ui_widget("column",host,"").unwrap()
 match mount_profile(slot,"/tmp/refused")
  Result.Ok(value) -> return 1
  Result.Error(message) -> println(message)
 end match
 let first = mount_profile(slot,"/tmp/nil profile-π").unwrap()
 if show_view(first).unwrap() != 1 then return 2 end if
 if mount(slot).is_ok() then return 3 end if
 if close_view(first).unwrap() != 1 then return 4 end if
 let second = mount_profile(slot,"/tmp/nil profile-π").unwrap()
 if first == second or show_view(first).is_ok() then return 5 end if
 if ui_close(host).unwrap() != 1 then return 6 end if
 if show_view(second).is_ok() then return 7 end if
 println("profile slot reused")
 return 0
end fn
'''.replace('"BROWSER_PROVIDER"', json.dumps(str(args.provider.resolve()), ensure_ascii=False))
                    exercise('mounted', mounted, 'webview: synthetic profile refused\nprofile slot reused\n', display=True)
                    print('GTK4 profile mount routes passed')
    print(f'WebView intrinsic ABI: {checks} checks passed')


if __name__ == '__main__':
    main()
