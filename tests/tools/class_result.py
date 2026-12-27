#!/usr/bin/env python3
"""Exercise the standard Result type with a class payload in Ny and Matrix."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]

# Unwrap twice, mutate through the second handle, then read via the first.
# The error arm must remain text even when the success arm is a class.
PROGRAM = {
    'ny': """module checks.class_result
import nil.std.core
pub class record_handle
    count: i64
    pub fn current(self) -> i64
        return self.count
    end fn
end class
pub class other_handle
    count: i64
end class
pub class child_handle inherits record_handle
end class
pub struct receipt
    held: record_handle
end struct
pub fn open_record(allowed: bool) -> Result<record_handle, text>
    if not allowed then
        return Result.Error("denied")
    end if
    let held = record_handle { count: 41 }
    return Result.Ok(held)
end fn
fn main() -> i32
    let opened = open_record(true)
    if opened.is_error() then return 1 end if
    let prior = opened.unwrap()
    let mut alias = opened.unwrap()
    println(prior.count)
    alias.count = 42
    println(prior.current())
    let closed = open_record(false)
    if not closed.is_error() then return 2 end if
    println(closed.unwrap_error())
    let mut pending: Option<record_handle> = Option.None
    if not pending.is_none() then return 3 end if
    pending = Option.Some(prior)
    let selected = pending.unwrap()
    let nested: Result<Option<record_handle>, text> = Result.Ok(Option.Some(selected))
    let inner = nested.unwrap()
    let mut recovered = inner.unwrap()
    recovered.count = 43
    println(prior.current())
    let issued = receipt { held: prior }
    let saved: Option<receipt> = Option.Some(issued)
    let restored = saved.unwrap()
    let mut restored_alias = restored.held
    restored_alias.count = 44
    println(prior.current())
    return 0
end fn
""",
    'matrix': """book checks.class_result
read nil.std.core
public record_handle begin class
    field count as number
    public current returns number begin paragraph
        give my count
    end paragraph
end class
public other_handle begin class
    field count as number
end class
public child_handle inherits record_handle begin class
end class
public receipt begin record
    field held as record_handle
end record
PendingRecord means Option of record_handle
public open_record receives allowed as boolean returns Result of record_handle, text begin paragraph
    when not allowed then
        give Result.Error holding "denied"
    end when
    value held is build record_handle with count being 41
    give Result.Ok holding held
end paragraph
main returns override integer begin paragraph
    value opened is open_record with true
    when opened.is_error with nothing then give 1 end when
    value prior is opened.unwrap with nothing
    variable alias is opened.unwrap with nothing
    say prior.count
    set alias.count to 42
    say prior.current with nothing
    value closed is open_record with false
    when not (closed.is_error with nothing) then give 2 end when
    say closed.unwrap_error with nothing
    variable pending as Option of record_handle is Option.None
    when not (pending.is_none with nothing) then give 3 end when
    set pending to Option.Some holding prior
    value selected is pending.unwrap with nothing
    value nested as Result of PendingRecord, text is Result.Ok holding (Option.Some holding selected)
    value inner is nested.unwrap with nothing
    variable recovered is inner.unwrap with nothing
    set recovered.count to 43
    say prior.current with nothing
    value issued is build receipt with held being prior
    value saved as Option of receipt is Option.Some holding issued
    value restored is saved.unwrap with nothing
    variable restored_alias is restored.held
    set restored_alias.count to 44
    say prior.current with nothing
    give 0
end paragraph
""",
}


# A user-defined enum must share the same checks as the standard library.
# A fresh constructor can convert a derived handle to the declared base view.
CUSTOM = """module custom.enums
class Counter
    count: i64
end class
class Specific inherits Counter
end class
enum Response<T>
    Ready(T)
    Empty
end enum
fn make(present: bool) -> Response<Counter>
    if present then return Response.Ready(Specific { count: 41 }) end if
    return Response.Empty
end fn
fn read_result(value: Response<Counter>) -> i64
    match value
        Response.Ready(data) -> return data.count
        Response.Empty -> return 0
    end match
    return -1
end fn
# The final exhaustive arm must still check the tag before loading a class.
fn read_final(value: Response<Counter>) -> i64
    match value
        Response.Empty -> return 0
        Response.Ready(data) -> return data.count
    end match
    return -1
end fn
fn main() -> i32
    println(read_result(make(true)))
    println(read_result(make(false)))
    println(read_final(make(true)))
    println(read_final(make(false)))
    return 0
end fn
"""


def rejected_cases(language):
    ny = language == 'ny'
    # A class with an identical field layout is still a different nominal type.
    yield 'wrong-class', 'Enum payload requires', ('Result.Ok(held)' if ny else 'Result.Ok holding held'), (
        'Result.Ok(other_handle { count: 41 })' if ny else
        'Result.Ok holding (build other_handle with count being 41)')
    yield 'wrong-error', 'Enum payload requires', '"denied"', '404'
    yield 'wrong-nested', 'Enum payload requires', (
        'Option.Some(selected)' if ny else 'Option.Some holding selected'), (
        'Option.Some(404)' if ny else 'Option.Some holding 404')
    yield 'missing-ok', "variant 'Ok' requires 1", (
        'Result.Ok(held)' if ny else 'Result.Ok holding held'), 'Result.Ok'
    yield 'extra-none', "variant 'None' requires 0", 'Option.None', (
        'Option.None(prior)' if ny else 'Option.None holding prior')
    # An existing container cannot be widened like a fresh class handle.
    if ny:
        yield 'widen-result', 'Return type mismatch', 'return Result.Ok(held)', (
            'let child: Result<child_handle, text> = Result.Ok(child_handle { count: 41 })\n'
            '    return child')
    else:
        yield 'widen-result', 'Return type mismatch', 'give Result.Ok holding held', (
            'value child as Result of child_handle, text is Result.Ok holding (build child_handle with count being 41)\n'
            '    give child')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--stdlib', type=Path, default=ROOT / 'nilstd/src')
    parser.add_argument('--native', action='store_true')
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)
    stdlib = args.stdlib.resolve(strict=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    routes = 'all' if args.native else 'text-interpreter,binary-interpreter,bundle-text,bundle-binary'
    modes = [('--no-bundle',), ('--no-bundle', '--emit-binary-nil'),
             ('--no-bundle', '--emit-binary-nil', '--no-typecheck')]
    rejected = 0
    if args.native:
        modes.append(('--native',))

    with tempfile.TemporaryDirectory(prefix='nil-class-result-') as temp:
        work = Path(temp).resolve()

        def run(*cmd, status=0):
            cp = subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                text=True, capture_output=True, timeout=120)
            if cp.returncode != status:
                raise AssertionError((cmd, cp.returncode, cp.stdout[:1800], cp.stderr[-1800:]))
            return cp

        oracle = work / 'expected.stdout'
        custom = work / 'custom.ny'
        custom.write_text(CUSTOM, encoding='utf-8', newline='\n')
        oracle.write_text('41\n0\n41\n0\n', encoding='utf-8', newline='\n')
        run(sys.executable, ROOT / 'tests/routes/ny_route_matrix.py',
            '--compiler', compiler, '--interpreter', interpreter, '--source', custom,
            '--expected-stdout', oracle, '--expected-exit', '0', '--strict',
            '--work-dir', work / 'custom', '--routes', routes, '--timeout', '30',
            '--compiler-arg=--no-stdlib')
        oracle.write_text('41\n42\ndenied\n43\n44\n', encoding='utf-8', newline='\n')
        for language, program in PROGRAM.items():
            source = work / f'valid.{language}'
            source.write_text(program, encoding='utf-8', newline='\n')
            # Analysis should agree with execution. Check it before spawning
            # all routes so a rejected constructor reports its source span.
            analysis = subprocess.run([compiler, '--sdk-path', stdlib, '--analyze', source],
                                      cwd=work, env=env, stdin=subprocess.DEVNULL,
                                      text=True, capture_output=True, timeout=30)
            report = json.loads(analysis.stdout)
            if analysis.returncode or not report['success']:
                raise AssertionError((source, report['diagnostics'], analysis.stderr))
            run(sys.executable, ROOT / 'tests/routes/ny_route_matrix.py',
                '--compiler', compiler, '--interpreter', interpreter, '--source', source,
                '--expected-stdout', oracle, '--expected-exit', '0', '--strict',
                '--work-dir', work / language, '--routes', routes, '--timeout', '30',
                '--compiler-arg=--sdk-path', '--compiler-arg=' + str(stdlib))
            for name, reason, before, after in rejected_cases(language):
                assert program.count(before) == 1
                invalid = program.replace(before, after)
                source = work / f'{name}.{language}'
                source.write_text(invalid, encoding='utf-8', newline='\n')
                report = json.loads(run(compiler, '--sdk-path', stdlib, '--analyze', source, status=1).stdout)
                errors = [d for d in report['diagnostics'] if d['severity'] == 'error']
                line = invalid.count('\n', 0, program.index(before) + len(after))
                if report['success'] or not any(
                        d['path'] and Path(d['path']) == source and d['start'] is not None and
                        invalid.count('\n', 0, d['start']) == line and
                        reason in d['message']
                        for d in errors):
                    raise AssertionError((source, errors))

                target = work / 'protected.nil'
                previous = b'last good build\n'
                for mode in modes:
                    target.write_bytes(previous)
                    result = run(compiler, '--quiet', '--sdk-path', stdlib, *mode,
                                 '-o', target, source, status=1)
                    if reason not in result.stderr or target.read_bytes() != previous:
                        raise AssertionError((source, mode, result.stderr))
                    rejected += 1
    print(f'Ny and Matrix class results passed on {6 if args.native else 4} routes. '
          f'{rejected} failed emissions preserved previous output.')


if __name__ == '__main__':
    main()
