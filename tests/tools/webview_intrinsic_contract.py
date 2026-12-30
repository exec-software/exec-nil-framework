#!/usr/bin/env python3
"""Check the WebView ABI and its optional provider operations without a desktop."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', required=True, type=Path)
    parser.add_argument('--interpreter', required=True, type=Path)
    parser.add_argument('--provider', required=True, type=Path)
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

        def run(command, status=0):
            nonlocal checks
            result = subprocess.run(list(map(str, command)), cwd=work, env=environment,
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
            assert result.returncode == status, (result.returncode, result.stdout, result.stderr)
            checks += 1
            return result

        imported = 'import nil.std.core.result\n'
        entry = 'fn main() -> i32\n return 0\nend fn\n'
        invalid = {
            'unknown': ('@intrinsic("webview.v1.unknown")\nfn provider() -> bool\n', 'Unknown WebView intrinsic'),
            'arity': (imported+'@intrinsic("webview.v1.configure")\nfn provider() -> Result<i64,text>\n', 'exact WebView ABI'),
            'graphics-argument': (imported+'@intrinsic("webview.v1.disable_graphics_acceleration")\nfn provider(window:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'width': (imported+'@intrinsic("webview.v1.show")\nfn provider(handle:i32) -> Result<i64,text>\n', 'exact WebView ABI'),
            'mount-width': (imported+'@intrinsic("webview.v1.mount")\nfn provider(handle:i32) -> Result<i64,text>\n', 'exact WebView ABI'),
            'browser-handle': (imported+'@intrinsic("webview.v1.browser")\nfn provider(handle:i32,command:i64) -> Result<text,text>\n', 'exact WebView ABI'),
            'browser-command': (imported+'@intrinsic("webview.v1.browser")\nfn provider(handle:i64,command:i32) -> Result<text,text>\n', 'exact WebView ABI'),
            'browser-result': (imported+'@intrinsic("webview.v1.browser")\nfn provider(handle:i64,command:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'number-result': (imported+'@intrinsic("webview.v1.poll")\nfn provider(handle:i64) -> Result<bool,text>\n', 'exact WebView ABI'),
            'text-result': (imported+'@intrinsic("webview.v1.event_text")\nfn provider(handle:i64,field:text) -> Result<i64,text>\n', 'exact WebView ABI'),
            'folder-title': (imported+'@intrinsic("webview.v1.select_folder")\nfn provider(handle:i64,title:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'file-filters': (imported+'@intrinsic("webview.v1.select_file")\nfn provider(handle:i64,title:text,filters:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'save-file-name': (imported+'@intrinsic("webview.v1.save_file")\nfn provider(handle:i64,title:text,name:i64,filters:text) -> Result<i64,text>\n', 'exact WebView ABI'),
            'window-command': (imported+'@intrinsic("webview.v1.window_control")\nfn provider(handle:i64,command:text) -> Result<i64,text>\n', 'exact WebView ABI'),
            'modal-parent': (imported+'@intrinsic("webview.v1.configure_modal")\nfn provider(child:i64,parent:text) -> Result<i64,text>\n', 'exact WebView ABI'),
            'chrome-document': (imported+'@intrinsic("webview.v1.configure_chrome")\nfn provider(handle:i64,document:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'inspector-mode': (imported+'@intrinsic("webview.v1.configure_inspector")\nfn provider(handle:i64,mode:text,document:text) -> Result<i64,text>\n', 'exact WebView ABI'),
            'bounds-value': (imported+'@intrinsic("webview.v1.window_bounds")\nfn provider(handle:i64,x:i64,y:i64,w:i64,h:i64) -> Result<i64,text>\n', 'exact WebView ABI'),
            'preview-value': (imported+'@intrinsic("webview.v1.preview")\nfn provider(handle:i64,command:i64,argument:text) -> Result<i64,text>\n', 'exact WebView ABI'),
            'clipboard-value': (imported+'@intrinsic("webview.v1.clipboard")\nfn provider(handle:i64,command:i64,argument:text) -> Result<text,text>\n', 'exact WebView ABI'),
            'tray-command': (imported+'@intrinsic("webview.v1.tray")\nfn provider(handle:i64,command:text,argument:text) -> Result<i64,text>\n', 'exact WebView ABI'),
            'microphone-command': (imported+'@intrinsic("webview.v1.microphone")\nfn provider(handle:i64,command:text,argument:text) -> Result<i64,text>\n', 'exact WebView ABI'),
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
        for name, (declaration, diagnostic) in invalid.items():
            source, output = work/(name+'.ny'), work/(name+'.nil')
            source.write_text(declaration+entry, newline='\n')
            output.write_bytes(b'previous artifact')
            result = run([*base, '--no-bundle', '-o', output, source], 1)
            assert diagnostic in result.stderr
            assert output.read_bytes() == b'previous artifact'

        for name, declaration, expression in (
            ('arity', imported+'@intrinsic("webview.v1.configure")\nfn provider() -> Result<i64,text>\n', 'provider()'),
            ('return', '@intrinsic("webview.v1.poll")\nfn provider(handle:i64) -> i64\n', 'provider(0)'),
            ('browser', imported+'@intrinsic("webview.v1.browser")\nfn provider(handle:i64,command:i32) -> Result<text,text>\n', 'provider(0,1)'),
        ):
            source, output = work/('unchecked-'+name+'.ny'), work/('unchecked-'+name+'.nil')
            source.write_text(declaration+'fn main() -> i32\n let value = '+expression+'\n return 0\nend fn\n', newline='\n')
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

        source = work/'checked.ny'
        # Exercise the public symbol via an absolute path to the synthetic peer.
        # The VM, native runtime and JIT must agree on string results.
        navigation = ''
        failures = (
            'configuration', 'mount', 'graphics configuration', 'event', 'browser',
            'folder selection', 'file selection', 'Save As', 'window control',
            'modal window', 'client chrome', 'local inspector', 'preview', 'clipboard',
            'tray', 'microphone', 'window bounds', 'minimum window size', 'spelling',
            'spelling words', 'screenshot', 'named screenshot',
        )
        expected = ''.join(f'checked WebView {operation} failure\n' for operation in failures)
        if sys.platform.startswith('linux'):
            navigation = '''
 let configured = configure("BROWSER_PROVIDER").unwrap()
 let handle = open_view("browser",640,480).unwrap()
 println(window_control(handle,0).unwrap())
 println(window_bounds(handle,0,0,-1,-1).unwrap())
 println(set_minimum_window_size(handle,280,180).unwrap())
 println(preview(handle,8,"").unwrap())
 println(browser(handle,1).unwrap())
 println(browser(handle,6).unwrap())
 let accepted = navigate(handle,"https://example.test/").unwrap()
 println(browser(handle,9).unwrap())
 println(browser(handle,8).unwrap())
 match browser(handle,10)
  Result.Ok(value) -> return 31
  Result.Error(message) -> println("invalid command rejected")
 end match
'''.replace('"BROWSER_PROVIDER"', json.dumps(str(args.provider.resolve()), ensure_ascii=False))
            expected += '16\n{"x":0,"y":24,"width":1280,"height":1000}\n1\n44\n'
            expected += '1\n0\nhttps://example.test/\n1https://example.test/\ninvalid command rejected\n'
        source.write_text(imported+'''@intrinsic("webview.v1.configure")
fn configure(path:text) -> Result<i64,text>
@intrinsic("webview.v1.window")
fn open_view(title:text,width:i64,height:i64) -> Result<i64,text>
@intrinsic("webview.v1.navigate")
fn navigate(handle:i64,url:text) -> Result<i64,text>
@intrinsic("webview.v1.browser")
fn browser(handle:i64,command:i64) -> Result<text,text>
@intrinsic("webview.v1.mount")
fn mount(parent:i64) -> Result<i64,text>
@intrinsic("webview.v1.disable_graphics_acceleration")
fn disable_graphics_acceleration() -> Result<i64,text>
@intrinsic("webview.v1.event_text")
fn event_text(snapshot:i64,field:text) -> Result<text,text>
@intrinsic("webview.v1.select_folder")
fn select_folder(handle:i64,title:text) -> Result<i64,text>
@intrinsic("webview.v1.select_file")
fn select_file(handle:i64,title:text,filters:text) -> Result<i64,text>
@intrinsic("webview.v1.save_file")
fn save_file(handle:i64,title:text,name:text,filters:text) -> Result<i64,text>
@intrinsic("webview.v1.window_control")
fn window_control(handle:i64,command:i64) -> Result<i64,text>
@intrinsic("webview.v1.configure_modal")
fn configure_modal(child:i64,parent:i64) -> Result<i64,text>
@intrinsic("webview.v1.configure_chrome")
fn configure_chrome(handle:i64,document:text) -> Result<i64,text>
@intrinsic("webview.v1.configure_inspector")
fn configure_inspector(handle:i64,mode:i64,document:text) -> Result<i64,text>
@intrinsic("webview.v1.preview")
fn preview(handle:i64,command:i64,argument:text) -> Result<text,text>
@intrinsic("webview.v1.clipboard")
fn clipboard(handle:i64,command:i64,argument:text) -> Result<i64,text>
@intrinsic("webview.v1.tray")
fn tray(handle:i64,command:i64,argument:text) -> Result<i64,text>
@intrinsic("webview.v1.microphone")
fn microphone(handle:i64,command:i64,argument:text) -> Result<i64,text>
@intrinsic("webview.v1.window_bounds")
fn window_bounds(handle:i64,x:i64,y:i64,width:i64,height:i64) -> Result<text,text>
@intrinsic("webview.v1.set_minimum_window_size")
fn set_minimum_window_size(handle:i64,width:i64,height:i64) -> Result<i64,text>
@intrinsic("webview.v1.configure_spelling")
fn configure_spelling(handle:i64,document:text) -> Result<i64,text>
@intrinsic("webview.v1.spelling_words")
fn spelling_words(handle:i64,command:i64,argument:text) -> Result<text,text>
@intrinsic("webview.v1.screenshot")
fn screenshot(handle:i64,command:i64,argument:text) -> Result<text,text>
@intrinsic("webview.v1.named_screenshot")
fn named_screenshot(handle:i64,command:i64,argument:text) -> Result<text,text>
fn main() -> i32
 match configure("relative-provider")
  Result.Ok(value) -> return 8
  Result.Error(message) -> println("checked WebView configuration failure")
 end match
 match mount(0)
  Result.Ok(value) -> return 29
  Result.Error(message) -> println("checked WebView mount failure")
 end match
 match disable_graphics_acceleration()
  Result.Ok(value) -> return 21
  Result.Error(message) -> println("checked WebView graphics configuration failure")
 end match
 match event_text(0,"payload_json")
  Result.Ok(value) -> return 9
  Result.Error(message) -> println("checked WebView event failure")
 end match
 match browser(0,1)
  Result.Ok(value) -> return 30
  Result.Error(message) -> println("checked WebView browser failure")
 end match
 match select_folder(0,"Choose folder")
  Result.Ok(value) -> return 10
  Result.Error(message) -> println("checked WebView folder selection failure")
 end match
 match select_file(0,"Choose file","[]")
  Result.Ok(value) -> return 14
  Result.Error(message) -> println("checked WebView file selection failure")
 end match
 match save_file(0,"Save As","export.json","[]")
  Result.Ok(value) -> return 17
  Result.Error(message) -> println("checked WebView Save As failure")
 end match
 match window_control(0,0)
  Result.Ok(value) -> return 11
  Result.Error(message) -> println("checked WebView window control failure")
 end match
 match configure_modal(0,0)
  Result.Ok(value) -> return 12
  Result.Error(message) -> println("checked WebView modal window failure")
 end match
 match configure_chrome(0,"http://127.0.0.1/")
  Result.Ok(value) -> return 13
  Result.Error(message) -> println("checked WebView client chrome failure")
 end match
 match configure_inspector(0,1,"http://127.0.0.1/")
  Result.Ok(value) -> return 19
  Result.Error(message) -> println("checked WebView local inspector failure")
 end match
 match preview(0,7,"")
  Result.Ok(value) -> return 15
  Result.Error(message) -> println("checked WebView preview failure")
 end match
 match clipboard(0,1,"")
  Result.Ok(value) -> return 20
  Result.Error(message) -> println("checked WebView clipboard failure")
 end match
 match tray(0,1,"")
  Result.Ok(value) -> return 16
  Result.Error(message) -> println("checked WebView tray failure")
 end match
 match microphone(0,2,"")
  Result.Ok(value) -> return 18
  Result.Error(message) -> println("checked WebView microphone failure")
 end match
 match window_bounds(0,0,0,-1,-1)
  Result.Ok(value) -> return 22
  Result.Error(message) -> println("checked WebView window bounds failure")
 end match
 match set_minimum_window_size(0,280,180)
  Result.Ok(value) -> return 23
  Result.Error(message) -> println("checked WebView minimum window size failure")
 end match
 match configure_spelling(0,"http://127.0.0.1/")
  Result.Ok(value) -> return 24
  Result.Error(message) -> println("checked WebView spelling failure")
 end match
 match spelling_words(0,2,"")
  Result.Ok(value) -> return 25
  Result.Error(message) -> println("checked WebView spelling words failure")
 end match
 match screenshot(0,1,"")
  Result.Ok(value) -> return 26
  Result.Error(message) -> println("checked WebView screenshot failure")
 end match
 match named_screenshot(0,6,"")
  Result.Ok(value) -> return 27
  Result.Error(message) -> println("checked WebView named screenshot failure")
 end match
''' + navigation + '''
 return 0
end fn
''', newline='\n')
        for route in ['text', 'binary', 'bundle'] + (['native', 'jit'] if args.llvm == 'ON' else []):
            output = work/('checked-'+route)
            flags = (['--native', '--jit'] if route == 'jit' else ['--native'] if route == 'native'
                     else [] if route == 'bundle' else ['--no-bundle'])
            if route == 'binary': flags += ['--emit-binary-nil']
            result = run([*base, *flags, '-o', output, source])
            if route != 'jit':
                executable = output.with_suffix('.exe') if os.name == 'nt' and route in ('native', 'bundle') else output
                command = [interpreter, '--no-ai', output] if route in ('text', 'binary') else [executable]
                result = run(command)
            assert result.stdout == expected, (route, result.stdout, result.stderr)
            assert not result.stderr
            if args.llvm == 'ON' and route in ('text', 'binary'):
                obj, ir = work/(route+'.o'), work/(route+'.ll')
                run([assembler, '-o', obj, '--emit-llvm', ir, output])
                assert obj.stat().st_size and 'call i32 @nyrt_webview_v1_browser(' in ir.read_text()
    print(f'WebView intrinsic ABI: {checks} checks passed')


if __name__ == '__main__':
    main()
