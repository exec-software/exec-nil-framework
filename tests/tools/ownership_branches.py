#!/usr/bin/env python3
"""Only paths reaching an ownership join contribute moves and active loans."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


REPO = Path(__file__).resolve().parents[2]

# Modes 0, 1 and 2 return through match, loop and switch respectively.
# Mode 3 reads the original owner after the loop. The drain loop continues
# with an expired exclusive loan and then consumes its owner before breaking.
# In recovered, cleanup replaces either loop exit with a return. Only a
# zero-trip loop can reach the final read of the original owner.
FLOW = {
    'ny': """fn scan(mode: i64) -> i64
    let mut frame = owned<i64>(1)
    frame[0] = 10
    if mode < 2 then
        match mode
            0 ->
                let matched = owned_move(frame)
                return matched[0]
            _ -> frame[0] = 20
        end match
    end if
    switch mode
        case 2:
            let dispatched = owned_move(frame)
            return dispatched[0] + 20
        default:
            break
    end switch
    for index in range(3)
        if index == mode then
            let found = owned_move(frame)
            return found[0] + index
        else
            continue
        end if
    end for
    return frame[0] + 30
end fn

fn drain() -> i64
    let mut frame = owned<i64>(1)
    let mut total: i64 = 0
    while total < 2
        if total == 0 then
            let writer = owned_borrow_mut(frame)
            writer[0] = 50
            total = total + 1
            continue
        end if
        let final_frame = owned_move(frame)
        total = final_frame[0]
        break
    end while
    return total
end fn

fn recovered(mode: i64) -> i64
    let mut frame = owned<i64>(1)
    frame[0] = 60
    for index in range(mode)
        let saved = owned_move(frame)
        attempt
            if mode == 1 then
                break
            else
                continue
            end if
        recover
            return saved[0] + mode
        end attempt
    end for
    return frame[0]
end fn

fn main() -> i32
    for mode in range(4)
        println(scan(mode))
    end for
    println(drain())
    for mode in range(3)
        println(recovered(mode))
    end for
    return 0
end fn
""",
    'matrix': """book tests.flow

scan receives mode as number returns number begin paragraph
    own variable frame as array of number sized 1
    set frame at 0 to 10
    when mode is less than 2 then
        consider mode
            when 0 then begin block
                move frame into matched
                give matched at 0
            end block
            otherwise set frame at 0 to 20
        end consider
    end when
    switch mode
        case 2 then
            move frame into dispatched
            give (dispatched at 0) plus 20
        otherwise
            repeat forever
                borrow reader from frame
                stop switching
            end repeat
            give 99
    end switch
    repeat for index from 0 to 3
        when index equals mode then
            move frame into found
            give (found at 0) plus index
        otherwise
            continue repeating
        end when
    end repeat
    give (frame at 0) plus 30
end paragraph

drain returns number begin paragraph
    own variable frame as array of number sized 1
    variable total as number is 0
    repeat while total is less than 2
        switch total
            case 0 then
                borrow writer from frame exclusively
                set writer at 0 to 50
                set total to total plus 1
                continue repeating
            otherwise
                move frame into final-frame
                set total to final-frame at 0
                stop repeating
        end switch
        give 99
    end repeat
    give total
end paragraph

recovered receives mode as number returns number begin paragraph
    own variable frame as array of number sized 1
    set frame at 0 to 60
    repeat for index from 0 to mode
        move frame into saved
        attempt
            when mode equals 1 then
                stop repeating
            otherwise
                continue repeating
            end when
        always
            give (saved at 0) plus mode
        end attempt
    end repeat
    give frame at 0
end paragraph

main returns override integer begin paragraph
    repeat for mode from 0 to 4
        say scan with mode
    end repeat
    say drain with nothing
    repeat for mode from 0 to 3
        say recovered with mode
    end repeat
    give 0
end paragraph
""",
}

MOVED = "use after move of 'frame'"
LOOP = 'cannot move an outer owner across a loop boundary'
INVALID = [
    ('reaching', MOVED,
     'if mode == 0 then\nlet moved = owned_move(frame)\nend if\nprintln(frame[0])',
     'when mode equals 0 then\nmove frame into moved\nend when\nsay frame at 0'),
    ('returned', MOVED,
     'if mode == 0 then\nlet moved = owned_move(frame)\nreturn frame[0]\nend if',
     'when mode equals 0 then\nmove frame into moved\ngive frame at 0\nend when'),
    ('borrowed', 'borrow is live',
     'let reader = owned_borrow(frame)\nif mode == 0 then\nlet moved = owned_move(frame)\nreturn moved[0]\nend if',
     'borrow reader from frame\nwhen mode equals 0 then\nmove frame into moved\ngive moved at 0\nend when'),
    ('continue', LOOP,
     'for index in range(2)\nlet moved = owned_move(frame)\ncontinue\nend for',
     'repeat for index from 0 to 2\nmove frame into moved\ncontinue repeating\nend repeat'),
    ('backedge', LOOP,
     'for index in range(2)\nlet moved = owned_move(frame)\nend for',
     'repeat for index from 0 to 2\nmove frame into moved\nend repeat'),
    ('conditional-cleanup-break', MOVED,
     'for index in range(2)\nlet saved = owned_move(frame)\nattempt\nbreak\nrecover\n'
     'if mode == 1 then\nreturn saved[0]\nend if\nend attempt\nend for\nprintln(frame[0])',
     'repeat for index from 0 to 2\nmove frame into saved\nattempt\nstop repeating\nalways\n'
     'when mode equals 1 then\ngive saved at 0\nend when\nend attempt\nend repeat\nsay frame at 0'),
    ('conditional-cleanup-continue', LOOP,
     'for index in range(2)\nlet saved = owned_move(frame)\nattempt\ncontinue\nrecover\n'
     'if mode == 1 then\nreturn saved[0]\nend if\nend attempt\nend for',
     'repeat for index from 0 to 2\nmove frame into saved\nattempt\ncontinue repeating\nalways\n'
     'when mode equals 1 then\ngive saved at 0\nend when\nend attempt\nend repeat'),
    ('break', MOVED,
     'while mode == 0\nlet moved = owned_move(frame)\nbreak\nend while\nprintln(frame[0])',
     'repeat while mode equals 0\nswitch mode\ncase 0 then\nmove frame into moved\n'
     'stop repeating\notherwise give 1\nend switch\nend repeat\nsay frame at 0'),
    ('switch-break', MOVED,
     'switch mode\ncase 0:\nlet moved = owned_move(frame)\nbreak\ndefault:\nreturn 1\nend switch\nprintln(frame[0])',
     'switch mode\ncase 0 then\nrepeat forever\nmove frame into moved\nstop switching\n'
     'end repeat\ngive 1\notherwise give 2\nend switch\nsay frame at 0'),
    ('match', MOVED,
     'match mode\n0 -> let moved = owned_move(frame)\n_ -> return 1\nend match\nprintln(frame[0])',
     'consider mode\nwhen 0 then move frame into moved\notherwise give 1\nend consider\nsay frame at 0'),
    ('fallthrough', MOVED,
     'switch mode\ncase 0:\nlet moved = owned_move(frame)\ndefault:\nreturn frame[0]\nend switch',
     'switch mode\ncase 0 then\nmove frame into moved\notherwise\ngive frame at 0\nend switch'),
]


def invalid_program(lang, ny, matrix):
    if lang == 'ny':
        return ('fn inspect(mode: i64) -> i64\nlet mut frame = owned<i64>(1)\n'
                f'{ny}\nreturn 0\nend fn\nfn main() -> i32\nprintln(inspect(0))\nreturn 0\nend fn\n')
    return ('book tests.invalid\ninspect receives mode as number returns number begin paragraph\n'
            f'own variable frame as array of number sized 1\n{matrix}\ngive 0\nend paragraph\n'
            'main returns override integer begin paragraph\nsay inspect with 0\ngive 0\nend paragraph\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--native', action='store_true')
    args = parser.parse_args()
    compiler, interpreter = args.compiler.resolve(strict=True), args.interpreter.resolve(strict=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NY_', 'NIL_'))}
    routes = 'all' if args.native else 'text-interpreter,binary-interpreter,bundle-text,bundle-binary'

    with tempfile.TemporaryDirectory(prefix='nil-owned-branches-') as folder:
        work = Path(folder).resolve()
        out = work / 'out'
        out.mkdir()

        def run(cmd, code=0):
            result = subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, timeout=120,
                                    text=True, capture_output=True)
            if result.returncode != code:
                raise AssertionError((cmd, result.returncode, result.stdout[-1800:], result.stderr[-1800:]))
            return result

        def execute(source, expected):
            oracle = work / 'expected.stdout'
            oracle.write_text(expected, encoding='utf-8', newline='\n')
            run([sys.executable, REPO / 'tests/routes/ny_route_matrix.py',
                 '--compiler', compiler, '--interpreter', interpreter, '--source', source,
                 '--expected-stdout', oracle, '--expected-exit', '0', '--strict',
                 '--work-dir', work / source.name.replace('.', '-'), '--routes', routes,
                 '--compiler-arg=--no-stdlib', '--timeout', '30'])

        def reject(source, reason, *options):
            base = [compiler, '--no-stdlib', *options]
            report = json.loads(run([*base, '--analyze', source], 1).stdout)
            errors = [d for d in report['diagnostics'] if d['severity'] == 'error']
            if report['success'] or not any(
                d['message'].startswith('Ownership:') and reason in d['message']
                and d['start'] is not None and Path(d['path']) == source for d in errors
            ):
                raise AssertionError((source, reason, errors))
            target = out / 'attempt.nil'
            before = {target: b'previous artifact\n'}
            target.write_bytes(before[target])
            for flags in ([], ['--emit-binary-nil'], ['--no-typecheck'],
                          ['--no-typecheck', '--emit-binary-nil']):
                cp = run([*base, '--quiet', '--no-bundle', *flags, '-o', target, source], 1)
                missing_proof = '--no-typecheck' in flags and 'checked affine lifetime proof' in cp.stderr
                if reason not in cp.stderr and not missing_proof:
                    raise AssertionError((source, flags, cp.stderr))
                if {p: p.read_bytes() for p in out.iterdir()} != before:
                    raise AssertionError((source, flags, 'failed compilation changed output'))

        for lang in ('ny', 'matrix'):
            example = REPO / 'examples/ownership' / f'branches.{lang}'
            execute(example, '20\n30\n')
            reject(example, MOVED, '--no-branch-ownership')
            restored = work / f'restored-{lang}.nil'
            run([compiler, '--no-stdlib', '--no-branch-ownership', '--branch-ownership',
                 '--quiet', '--no-bundle', '-o', restored, example])
            if run([interpreter, '--no-ai', restored]).stdout != '20\n30\n':
                raise AssertionError((example, 're-enabling ownership changed the result'))

            flow = work / f'flow.{lang}'
            flow.write_text(FLOW[lang], encoding='utf-8', newline='\n')
            execute(flow, '10\n21\n30\n40\n50\n60\n61\n62\n')
            for name, reason, ny, matrix in INVALID:
                path = work / f'{name}.{lang}'
                path.write_text(invalid_program(lang, ny, matrix), encoding='utf-8', newline='\n')
                reject(path, reason)

    print(f'Ny and Matrix ownership branches passed on {6 if args.native else 4} routes '
          f'with {len(INVALID)} invalid cases each.')


if __name__ == '__main__':
    main()
