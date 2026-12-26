#!/usr/bin/env python3
"""Check declared scalar effects in both languages through each enabled execution route."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
QUOTES = '500\n625\n975\n1100\n5250\n-1\n'

# A recursive cycle is legal when its complete body fits the caller's budget.
# This also checks an ordinary local mutation and a permitted output helper.
RECURSION = {
    'ny': """@effects(none)
fn triangular(n: i64) -> i64
    if n <= 0 then
        return 0
    end if
    let mut result = triangular(n - 1)
    result = result + n
    return result
end fn

@effects(none)
fn score(n: i64) -> i64
    let mut total: i64 = 0
    for index in range(n)
        switch index
            case 0:
                total = total + 10
                break
            case 1:
                total = total + 20
                break
            default:
                total = total + index
        end switch
    end for
    return total
end fn

fn report(n: i64)
    println(triangular(n))
end fn

@effects(output)
fn main() -> i32
    report(10)
    println(score(4))
    return 0
end fn
""",
    'matrix': """book tests.recursion
@effects(none)
triangular receives n as number returns number begin paragraph
    when n is at most 0 then
        give 0
    end when
    variable result is triangular with (n minus 1)
    set result to result plus n
    give result
end paragraph

@effects(none)
score receives n as number returns number begin paragraph
    variable total as number is 0
    repeat for index from 0 to n
        switch index
            case 0 then
                set total to total plus 10
                stop switching
            case 1 then
                set total to total plus 20
                stop switching
            otherwise
                set total to total plus index
        end switch
    end repeat
    give total
end paragraph

report receives n as number begin paragraph
    say triangular with n
end paragraph

note effects with output
main returns override integer begin paragraph
    evaluate report with 10
    say score with 4
    give 0
end paragraph
""",
}


def rejected_cases(language):
    """Reject invalid limits, misplaced promises and hidden effects even in unused functions."""
    ny = language == 'ny'
    main = ('fn main() -> i32\nreturn 0\nend fn\n' if ny else
            'main returns override integer begin paragraph\ngive 0\nend paragraph\n')

    def unit(source):
        return ('' if ny else 'book tests.invalid\n') + source + '\n' + main

    def fn(name, body, signature=None):
        if ny:
            return f'fn {name}({signature or "n: i64"}) -> i64\n{body}\nend fn\n'
        return f'{name} receives {signature or "n as number"} returns number begin paragraph\n{body}\nend paragraph\n'

    give = 'return ' if ny else 'give '
    identity = give + 'n'
    echo = 'println(n)' if ny else 'say n'
    call = give + ('helper(n)' if ny else 'helper with n')
    none = '@effects(none)\n'
    output = '@effects(output)\n'
    for name, annotation in (
        ('missing', '@effects'), ('empty', '@effects()'), ('unknown', '@effects(files)'),
        ('quoted', '@effects("none")'), ('named', '@effects(mode=none)'),
        ('mixed', '@effects(none, output)'), ('duplicate', '@effects(none)\n@effects(output)'),
    ):
        yield name, unit(annotation + '\n' + fn('probe', identity))

    yield 'console', unit(none + fn('probe', echo + '\n' + identity))
    text = 'println("quote")' if ny else 'say "quote"'
    yield 'output-text', unit(output + fn('probe', text + '\n' + identity))
    yield 'wider', unit(output + fn('helper', identity) + none + fn('probe', call))
    # A narrower root must check an unannotated helper even if a wider root
    # previously reached it. Do not lose the effect hidden behind the guard.
    branch = ('if false then\nprintln(n)\nend if' if ny else 'when no then\nsay n\nend when')
    yield 'transitive', unit(fn('leaf', branch + '\n' + identity) +
                             fn('helper', give + ('leaf(n)' if ny else 'leaf with n')) +
                             output + fn('verbose', call) + none + fn('probe', call))

    shared = 'let mut counter: i64 = 0\n' if ny else 'variable counter as number is 0\n'
    assign = 'counter = n' if ny else 'set counter to n'
    yield 'global-read', unit(shared + output + fn('probe', give + 'counter'))
    yield 'global-write', unit(shared + none + fn('probe', assign + '\n' + identity))
    # Matrix requires an initializer. A new binding cannot obscure a read
    # of the outer name in that initializer or after the local block ends.
    shadow = ('let mut counter: i64\nreturn counter' if ny else
              'value counter as number is counter\ngive counter')
    yield 'shadow', unit(shared + none + fn('probe', shadow))
    after = ('if n > 0 then\nlet counter = n\nreturn counter\nend if\nreturn counter' if ny else
             'when n is greater than 0 then\nvalue counter is n\ngive counter\nend when\ngive counter')
    yield 'after-shadow', unit(shared + none + fn('probe', after))
    # Matrix diagnoses duplicate declarations during parsing.
    if ny:
        yield 'duplicate-helper', unit(fn('helper', identity) + fn('helper', give + '7') +
                                       none + fn('probe', call))
    # Even an output-capable function with no actual print is too broad
    # for an isolated worker. Check both direct and transitive selection.
    for worker in ('helper', 'relay'):
        declarations = output + fn('helper', identity)
        if worker == 'relay':
            declarations += fn('relay', call)
        if ny:
            program = (declarations + 'fn main() -> i32\nlet items: array<i64> = [1 as i64]\n'
                       f'let results = parallel_map({worker}, items)\nprintln(results[0])\nreturn 0\nend fn\n')
        else:
            program = ('book tests.workers\n' + declarations +
                       'main returns override integer begin paragraph\n'
                       'value items as array of number is [1 becomes number]\n'
                       f'value results is apply {worker} across items\nsay results at 0\ngive 0\nend paragraph\n')
        yield 'worker-' + worker, program
    yield 'reference', unit(none + fn('probe', identity, 'ref n: i64' if ny else 'reference n as number'))
    yield 'default', unit(none + fn('probe', identity, 'n: i64 = 1' if ny else 'n as number defaulting to 1'))
    yield 'variadic', unit(none + fn('probe', give + '0', '..n: i64' if ny else 'more n as number'))
    yield 'generic', unit(none + fn('probe<T>' if ny else 'probe of type T', identity))
    yield 'aggregate', unit(none + fn('probe', give + '0', 'n: array<i64>' if ny else 'n as array of number'))

    indirect = ('let callback = helper\nreturn callback(n)' if ny else
                'value callback is helper\ngive callback with n')
    yield 'indirect', unit(fn('helper', identity) + none + fn('probe', indirect))
    fault = ('struct Problem { code: i64 }\n' if ny else
             'Problem begin record\nfield code as number\nend record\n')
    raise_stmt = 'raise Problem { code: n }' if ny else 'raise Problem with code being n'
    yield 'fault', unit(fault + output + fn('probe', raise_stmt + '\n' + identity))
    timer = '@intrinsic("time.now")\nfn clock_ticks() -> i64\nend fn\n' if ny else ''
    yield 'clock', unit(timer + output + fn('probe', give + ('clock_ticks()' if ny else 'now in milliseconds')))
    method = ('class Meter\n@effects(none)\npub fn read(self) -> i64\nreturn 1\nend fn\nend class' if ny else
              'Meter begin class\n@effects(none)\npublic measure returns number begin paragraph\n'
              'give 1\nend paragraph\nend class')
    yield 'method', unit(method)
    yield 'startup', ('' if ny else 'book startup\n') + shared + none + main
    yield 'record', unit(none + ('struct Parcel { weight: i64 }' if ny else
                                  'Parcel begin record\nfield weight as number\nend record'))
    # Ny accepts some annotations on top-level statements and in bodies for
    # compatibility. An effect promise in either position must never disappear.
    if ny:
        yield 'terminator', unit(none + 'end module\n')
        yield 'statement', 'fn main() -> i32 { @effects(none) return 0 }\n'
        yield 'inside', 'fn main() -> i32\n@effects(none)\nreturn 0\nend fn\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--native', action='store_true')
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    routes = 'all' if args.native else 'text-interpreter,binary-interpreter,bundle-text,bundle-binary'
    rejected = 0
    with tempfile.TemporaryDirectory(prefix='nil-limits-') as directory:
        work = Path(directory).resolve()

        def run(*command, status=0):
            cp = subprocess.run(command, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                text=True, capture_output=True, timeout=120)
            if cp.returncode != status:
                raise AssertionError((command, cp.returncode, cp.stdout[:1800], cp.stderr[-1800:]))
            return cp

        def execute(source, expected, *flags):
            oracle = work / 'expected.stdout'
            oracle.write_text(expected, encoding='utf-8', newline='\n')
            run(sys.executable, ROOT / 'tests/routes/ny_route_matrix.py',
                '--compiler', compiler, '--interpreter', interpreter, '--source', source,
                '--expected-stdout', oracle, '--expected-exit', '0', '--strict',
                '--work-dir', work / source.name.replace('.', '-'), '--routes', routes,
                '--timeout', '30',
                *('--compiler-arg=' + flag for flag in flags))

        def reject(source, *flags):
            nonlocal rejected
            reason = '--no-effects' if flags else 'effect'
            base = [compiler, '--no-stdlib', *flags]
            report = json.loads(run(*base, '--analyze', source, status=1).stdout)
            if report['success'] or not any(
                d['severity'] == 'error' and reason in d['message'].lower() and
                d['start'] is not None and d['path'] and Path(d['path']) == source
                for d in report['diagnostics']
            ):
                raise AssertionError((source, report['diagnostics']))
            sentinel = b'previous build\n'
            target = work / 'protected.nil'
            for mode in ([], ['--no-typecheck', '--emit-binary-nil']):
                target.write_bytes(sentinel)
                cp = run(*base, '--quiet', '--no-bundle', *mode, '-o', target, source, status=1)
                if reason not in cp.stderr.lower() or target.read_bytes() != sentinel:
                    raise AssertionError((source, mode, cp.stderr))
                rejected += 1

        for language in ('ny', 'matrix'):
            sample = ROOT / 'examples/effects' / f'shipping.{language}'
            execute(sample, QUOTES)
            reject(sample, '--effects', '--no-effects')
            recursive = work / f'recursive.{language}'
            recursive.write_text(RECURSION[language], encoding='utf-8', newline='\n')
            restore = ['--no-effects', '--effects']
            run(compiler, '--analyze', '--no-stdlib', *restore, recursive)
            execute(recursive, '55\n35\n', *restore)
            # Existing code without a declaration retains its ordinary behavior.
            plain = work / f'plain.{language}'
            plain.write_text(''.join(line for line in RECURSION[language].splitlines(keepends=True)
                                     if not line.startswith(('@effects', 'note effects'))),
                             encoding='utf-8', newline='\n')
            for flags in ([], ['--no-effects']):
                run(compiler, '--analyze', '--no-stdlib', *flags, plain)
            for name, source in rejected_cases(language):
                path = work / f'{name}.{language}'
                path.write_text(source, encoding='utf-8', newline='\n')
                reject(path)

        # Each caller is written in the other language. A library's declared
        # upper bound matters even if the current implementation never prints.
        for provider_lang in ('ny', 'matrix'):
            root = work / ('library-' + provider_lang)
            root.mkdir()
            is_ny = provider_lang == 'ny'
            provider = root / ('rates.' + provider_lang)
            interface = root / 'rates.nil'
            caller = root / ('consumer.matrix' if is_ny else 'consumer.ny')
            provider.write_text(
                'module rates\n@effects(output)\npub fn price(x: i64) -> i64\nreturn x + 5\nend fn\n'
                if is_ny else
                'book rates\nnote Effects with OUTPUT\npublic price receives x as number returns number '
                'begin paragraph\ngive x plus 5\nend paragraph\n', encoding='utf-8', newline='\n')
            template = (
                'book consumer\nread rates\n@effects(LIMIT)\nestimate receives x as number returns number '
                'begin paragraph\ngive rates::price with x\nend paragraph\n'
                'main returns override integer begin paragraph\nsay estimate with 7\ngive 0\nend paragraph\n'
                if is_ny else
                'import rates\n@effects(LIMIT)\nfn estimate(x: i64) -> i64\nreturn rates::price(x)\nend fn\n'
                'fn main() -> i32\nprintln(estimate(7))\nreturn 0\nend fn\n')
            for form in ('source', 'binary'):
                if form == 'binary':
                    run(compiler, '--quiet', '--no-stdlib', '--no-bundle', '--emit-library',
                        '--emit-binary-nil', '-o', interface, provider)
                    provider.unlink()
                options = [compiler, '--no-stdlib', '-I', root]
                caller.write_text(template.replace('LIMIT', 'output'), encoding='utf-8', newline='\n')
                result = root / 'consumer.nil'
                run(*options, '--quiet', '--no-bundle', '-o', result, caller)
                assert run(interpreter, '--no-ai', result).stdout == '12\n'
                previous = result.read_bytes()
                caller.write_text(template.replace('LIMIT', 'none'), encoding='utf-8', newline='\n')
                report = json.loads(run(*options, '--analyze', caller, status=1).stdout)
                assert any(d['path'] and Path(d['path']) == caller and d['start'] is not None
                           and 'permits output' in d['message'] for d in report['diagnostics']), report
                assert not any(e['verified'] for e in report['reflection']['effects'])
                run(*options, '--quiet', '--no-typecheck', '--no-bundle', '-o', result, caller, status=1)
                assert result.read_bytes() == previous
                rejected += 1
    print(f'Ny and Matrix effect contracts passed on {6 if args.native else 4} routes. '
          f'{rejected} failed emissions preserved prior output.')


if __name__ == '__main__':
    main()
