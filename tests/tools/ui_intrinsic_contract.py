#!/usr/bin/env python3
"""UI provider declarations must preserve their exact checked cross-route ABI."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    compiler, interpreter = args.compiler.resolve(), args.interpreter.resolve()
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('NY_', 'NIL_'))}
    checks = 0
    with tempfile.TemporaryDirectory(prefix='nil-ui-intrinsic-') as directory:
        work = Path(directory)
        base = [compiler, '--quiet', '--sdk-path', ROOT / 'nilstd/src']

        def run(command, status=0):
            nonlocal checks
            result = subprocess.run(list(map(str, command)), cwd=work, env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True,
                                    text=True, timeout=120)
            assert result.returncode == status, (command, result.returncode, result.stdout, result.stderr)
            checks += 1
            return result

        entry = 'fn main() -> i32\n return 0\nend fn\n'
        imported = 'import nil.std.core.result\n'
        invalid = {
            'unknown': ('@intrinsic("ui.v1.unknown")\nfn provider() -> bool\n', 'Unknown UI intrinsic'),
            'arity': ('@intrinsic("ui.v1.available")\nfn provider(unused: i64) -> bool\n', 'exact UI ABI'),
            'scalar-width': (imported + '@intrinsic("ui.v1.read_text")\nfn provider(handle: i32) -> Result<text,text>\n', 'exact UI ABI'),
            'capability-result': ('@intrinsic("ui.v1.available")\nfn provider() -> i64\n', 'exact UI ABI'),
            'destroy-result': (imported + '@intrinsic("ui.v1.destroy_widget")\nfn provider(handle: i64) -> Result<bool,text>\n', 'exact UI ABI'),
            'place-arity': (imported + '@intrinsic("ui.v1.place_widget")\nfn provider(area: i64, child: i64, x: i64, y: i64) -> Result<i64,text>\n', 'exact UI ABI'),
            'place-width': (imported + '@intrinsic("ui.v1.place_widget")\nfn provider(area: i64, child: i64, x: i64, y: i64, width: i32, height: i64) -> Result<i64,text>\n', 'exact UI ABI'),
            'raise-result': (imported + '@intrinsic("ui.v1.raise_widget")\nfn provider(child: i64) -> Result<bool,text>\n', 'exact UI ABI'),
            'number-result': (imported + '@intrinsic("ui.v1.poll")\nfn provider(handle: i64) -> Result<bool,text>\n', 'exact UI ABI'),
            'text-result': (imported + '@intrinsic("ui.v1.read_text")\nfn provider(handle: i64) -> Result<i64,text>\n', 'exact UI ABI'),
            'error-payload': (imported + '@intrinsic("ui.v1.poll")\nfn provider(handle: i64) -> Result<i64,i64>\n', 'exact UI ABI'),
            'image-result': (imported + '@intrinsic("ui.v1.set_image")\nfn provider(handle: i64, path: text) -> Result<bool,text>\n', 'exact UI ABI'),
            'dialog-arity': (imported + '@intrinsic("ui.v1.dialog")\nfn provider(window: i64, kind: text, title: text) -> Result<i64,text>\n', 'exact UI ABI'),
            'link-argument': (imported + '@intrinsic("ui.v1.open_link")\nfn provider(window: i64, address: i64) -> Result<i64,text>\n', 'exact UI ABI'),
            'reference': (imported + '@intrinsic("ui.v1.read_text")\nfn provider(ref handle: i64) -> Result<text,text>\n', 'exact UI ABI'),
            'default': (imported + '@intrinsic("ui.v1.read_text")\nfn provider(handle: i64 = 0) -> Result<text,text>\n', 'exact UI ABI'),
            'variadic': (imported + '@intrinsic("ui.v1.read_text")\nfn provider(..handles: i64) -> Result<text,text>\n', 'exact UI ABI'),
            'generic': ('@intrinsic("ui.v1.available")\nfn provider<T>() -> bool\n', 'exact UI ABI'),
            'lookalike-result': ('''module impostor
enum Result<T,E>
 Ok(T)
 Error(E)
end enum
@intrinsic("ui.v1.read_text")
fn provider(handle: i64) -> Result<text,text>
''', 'exact UI ABI'),
        }
        for name, (declaration, diagnostic) in invalid.items():
            source = work / (name + '.ny')
            source.write_text(declaration + entry, newline='\n')
            output = work / (name + '.nil')
            output.write_bytes(b'previous artifact')
            result = run([*base, '--no-bundle', '-o', output, source], 1)
            assert diagnostic in result.stderr, (name, result.stderr)
            assert output.read_bytes() == b'previous artifact', name

        matrix = work / 'wrong-width.matrix'
        matrix.write_text('''book invalid-ui
read nil.std.core.result
note intrinsic "ui.v1.read_text"
provider receives handle as i32 returns Result of text, text
main returns number begin paragraph
 give 0
end paragraph
''', newline='\n')
        result = run([*base, '--no-bundle', '-o', work / 'matrix.nil', matrix], 1)
        assert 'exact UI ABI' in result.stderr, result.stderr

        # Matrix folding applies equally to public and private declarations,
        # and neither source order may silently turn a record into its factory.
        for reverse in (False, True):
            for record_visibility in ("", "public "):
                for function_visibility in ("", "public "):
                    record = record_visibility + "TextModel begin record\n field content as text\nend record\n"
                    function = function_visibility + "text-model returns number begin paragraph\n give 0\nend paragraph\n"
                    source = work / 'folded-collision.matrix'
                    source.write_text('book collisions\n' + (function + record if reverse else record + function) +
                                      'main returns number begin paragraph\n give 0\nend paragraph\n', newline='\n')
                    result = run([*base, '--no-bundle', '-o', work / 'collision.nil', source], 1)
                    assert 'Matrix names fold case and separators' in result.stderr, result.stderr
                    assert 'text-model' in result.stderr and 'TextModel' in result.stderr, result.stderr

        # Ny does not fold spelling, but the shared checker must also prevent
        # a function from replacing a type with the exact same module identity.
        for reverse in (False, True):
            record = 'struct Shared\n content: text\nend struct\n'
            function = 'fn Shared() -> i32\n return 0\nend fn\n'
            source = work / 'cross-kind.ny'
            source.write_text((function + record if reverse else record + function) + entry, newline='\n')
            result = run([*base, '--no-bundle', '-o', work / 'cross-kind.nil', source], 1)
            assert 'conflicts with another declaration kind' in result.stderr, result.stderr

        # Implementations refer to an existing declaration, while named tests
        # carry display metadata. Neither is another module-level value symbol.
        source = work / 'non-collisions.matrix'
        source.write_text('''book valid-declarations
TextModel begin record
 field content as text
end record
TextModel begin implementation
end implementation
TextModel begin test
 expect yes
end test
main returns number begin paragraph
 give 0
end paragraph
''', newline='\n')
        run([*base, '--no-bundle', '-o', work / 'valid-declarations.nil', source])

        # Disabling source checking must not permit an incompatible declaration
        # to reinterpret its return value in either backend.
        for name, declaration, expression in (
            ('unchecked-arity', '@intrinsic("ui.v1.available")\nfn provider(unused: i64) -> bool\n', 'provider(0)'),
            ('unchecked-return', '@intrinsic("ui.v1.available")\nfn provider() -> i64\n', 'provider()'),
        ):
            source = work / (name + '.ny')
            source.write_text(declaration + 'fn main() -> i32\n println(' + expression + ')\n return 0\nend fn\n', newline='\n')
            output = work / (name + '.nil')
            compiled = subprocess.run(list(map(str, [*base, '--no-typecheck', '--no-bundle', '-o', output, source])),
                                      cwd=work, env=env, capture_output=True, text=True, timeout=120)
            checks += 1
            if compiled.returncode == 0:
                result = run([interpreter, '--no-ai', output], 1)
            else:
                assert compiled.returncode == 1, compiled
                result = compiled
            assert 'UI ABI' in result.stderr, (name, result.stderr)
            if args.llvm == 'ON':
                output.write_bytes(b'previous artifact')
                result = run([*base, '--no-typecheck', '--native', '-o', output, source], 1)
                assert 'UI ABI' in result.stderr, result.stderr
                assert output.read_bytes() == b'previous artifact'

        # A valid declaration works without a display. Read failures are typed
        # Result errors, and obtaining a capability cannot open a window.
        source = work / 'checked.ny'
        source.write_text(imported + '''@intrinsic("ui.v1.available")
fn provider_available() -> flag
@intrinsic("ui.v1.read_text")
fn provider_text(handle: i64) -> Result<text,text>
@intrinsic("ui.v1.destroy_widget")
fn provider_destroy(handle: i64) -> Result<i64,text>
@intrinsic("ui.v1.place_widget")
fn provider_place_widget(area: i64, child: i64, x: i64, y: i64, width: i64, height: i64) -> Result<i64,text>
@intrinsic("ui.v1.raise_widget")
fn provider_raise_widget(child: i64) -> Result<i64,text>
@intrinsic("ui.v1.set_image")
fn provider_image(handle: i64, path: text) -> Result<i64,text>
@intrinsic("ui.v1.set_string")
fn provider_set_string(a: i64, b: text, c: text) -> Result<i64,text>
@intrinsic("ui.v1.dialog")
fn provider_dialog(a: i64, b: text, c: text, d: text) -> Result<i64,text>
@intrinsic("ui.v1.dismiss_dialog")
fn provider_dismiss_dialog(a: i64) -> Result<i64,text>
@intrinsic("ui.v1.set_clipboard")
fn provider_set_clipboard(a: i64, b: text) -> Result<i64,text>
@intrinsic("ui.v1.request_clipboard")
fn provider_request_clipboard(a: i64) -> Result<i64,text>
@intrinsic("ui.v1.open_link")
fn provider_open_link(a: i64, b: text) -> Result<i64,text>
fn main() -> i32
 let capability: bool = provider_available()
 let pictured = provider_image(0, "unused.png")
 match pictured
  Result.Ok(status) -> return 7
  Result.Error(message) -> println("checked image failure")
 end match
 let tried_set_string = provider_set_string(0, "tooltip", "x")
 match tried_set_string
  Result.Ok(status) -> return 6
  Result.Error(message) -> println("checked set_string failure")
 end match
 let tried_dialog = provider_dialog(0, "message", "x", "y")
 match tried_dialog
  Result.Ok(status) -> return 6
  Result.Error(message) -> println("checked dialog failure")
 end match
 let tried_dismiss_dialog = provider_dismiss_dialog(0)
 match tried_dismiss_dialog
  Result.Ok(status) -> return 6
  Result.Error(message) -> println("checked dismiss_dialog failure")
 end match
 let tried_set_clipboard = provider_set_clipboard(0, "x")
 match tried_set_clipboard
  Result.Ok(status) -> return 6
  Result.Error(message) -> println("checked set_clipboard failure")
 end match
 let tried_request_clipboard = provider_request_clipboard(0)
 match tried_request_clipboard
  Result.Ok(status) -> return 6
  Result.Error(message) -> println("checked request_clipboard failure")
 end match
 let tried_open_link = provider_open_link(0, "https://example.org")
 match tried_open_link
  Result.Ok(status) -> return 6
  Result.Error(message) -> println("checked open_link failure")
 end match
 let placed = provider_place_widget(0, 0, 10, 20, 100, 50)
 match placed
  Result.Ok(status) -> return 10
  Result.Error(message) -> println("checked place_widget failure")
 end match
 let raised = provider_raise_widget(0)
 match raised
  Result.Ok(status) -> return 11
  Result.Error(message) -> println("checked raise_widget failure")
 end match
 let destroyed = provider_destroy(0)
 match destroyed
  Result.Ok(status) -> return 8
  Result.Error(message) -> println("checked destroy failure")
 end match
 let result = provider_text(0)
 match result
  Result.Ok(value) -> return 9
  Result.Error(message) -> println("checked UI failure")
 end match
 return 0
end fn
''', newline='\n')
        for route in ['text', 'binary', 'bundle'] + (['native', 'jit'] if args.llvm == 'ON' else []):
            output = work / ('checked-' + route)
            flags = ['--native', '--jit'] if route == 'jit' else ['--native'] if route == 'native' else [] if route == 'bundle' else ['--no-bundle']
            if route == 'binary':
                flags += ['--emit-binary-nil']
            result = run([*base, *flags, '-o', output, source])
            if route != 'jit':
                command = [interpreter, '--no-ai', output] if route in ('text', 'binary') else [output]
                result = run(command)
            assert result.stdout == 'checked image failure\n' + ''.join(
                f'checked {name} failure\n' for name in ('set_string', 'dialog', 'dismiss_dialog', 'set_clipboard',
                                                         'request_clipboard', 'open_link', 'place_widget',
                                                         'raise_widget')) + 'checked destroy failure\nchecked UI failure\n', (route, result.stdout, result.stderr)
    print(f'UI intrinsic ABI: {checks} checks passed')


if __name__ == '__main__':
    main()
