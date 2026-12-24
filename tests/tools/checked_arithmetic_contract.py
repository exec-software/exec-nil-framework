"""Compare both language surfaces and every enabled route with Python integers."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
MINIMUM = -(1 << 63)
MAXIMUM = (1 << 63) - 1
# Include both sides of the square-root overflow boundary, exact and inexact
# quotients, and neighbors of the signed 32- and 64-bit limits.
MAGNITUDES = (1, 2, 3, 5, 7, 11, 1 << 31, 3037000499, 1 << 32, 1 << 53,
              MAXIMUM // 3, 1 << 62, MAXIMUM - 1)
VALUES = sorted({MINIMUM, 0} | {
    sign * (magnitude + delta)
    for magnitude in MAGNITUDES for delta in (-1, 0, 1) for sign in (-1, 1)
})

NY = """import nil.std.math
import nil.std.core

fn show(candidate: Option<i64>)
    match candidate
        Option.Some(answer) -> println(answer)
        Option.None -> println("none")
    end match
end fn

fn main() -> i32
    let inputs: array<i64> = [{values}]
    for left in inputs
        show(checked_neg_i64(left))
        for right in inputs
            show(checked_add_i64(left, right))
            show(checked_sub_i64(left, right))
            show(checked_mul_i64(left, right))
            show(checked_div_i64(left, right))
            show(checked_rem_i64(left, right))
        end for
    end for
    let mut capacity: i64 = 1152921504606846976
    while let Option.Some(larger) = checked_mul_i64(capacity, 2)
        if larger <= capacity then return 1 end if
        println(larger)
        capacity = larger
    end while
    return 0
end fn
"""

MATRIX = """book tests.arithmetic
read everything from nil.std.math
read everything from nil.std.core

show receives candidate as Option of number returns nothing begin paragraph
    consider candidate
        when Option.Some holding answer then say answer
        when Option.None then say "none"
    end consider
end paragraph

main returns override integer begin paragraph
    value inputs as array of number is [{values}]
    repeat for each left in inputs
        evaluate show with (checked-neg-i64 with operand being left)
        repeat for each right in inputs
            evaluate show with (checked-add-i64 with left being left, right being right)
            evaluate show with (checked-sub-i64 with left being left, right being right)
            evaluate show with (checked-mul-i64 with left being left, right being right)
            evaluate show with (checked-div-i64 with left being left, right being right)
            evaluate show with (checked-rem-i64 with left being left, right being right)
        end repeat
    end repeat
    variable capacity as number is 1152921504606846976
    repeat while value Option.Some holding larger is checked-mul-i64 with left being capacity, right being 2
        when larger is at most capacity then give 1 end when
        say larger
        set capacity to larger
    end repeat
    give 0
end paragraph
"""


def expected():
    for left in VALUES:
        yield -left
        for right in VALUES:
            yield left + right
            yield left - right
            yield left * right
            if not right or (left == MINIMUM and right == -1):
                yield None
                yield None
            else:
                # Python // rounds down, NIL division rounds toward zero.
                quotient = abs(left) // abs(right)
                if (left < 0) != (right < 0):
                    quotient = -quotient
                yield quotient
                yield left - quotient * right
    yield 1 << 61
    yield 1 << 62


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--interpreter', type=Path, required=True)
    parser.add_argument('--llvm', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    env = {k: v for k, v in os.environ.items() if not k.startswith(('NIL_', 'NY_'))}
    routes = 'all' if args.llvm == 'ON' else 'text-interpreter,binary-interpreter,bundle-text,bundle-binary'
    with tempfile.TemporaryDirectory(prefix='nil-checked-arithmetic-') as folder:
        work = Path(folder)
        oracle = work / 'arithmetic.stdout'
        answers = [str(n) if n is not None and MINIMUM <= n <= MAXIMUM else 'none' for n in expected()]
        oracle.write_text('\n'.join(answers) + '\n', encoding='utf-8')
        for language, template in [('ny', NY), ('matrix', MATRIX)]:
            source = work / ('arithmetic.' + language)
            source.write_text(template.format(values=', '.join(map(str, VALUES))), encoding='utf-8')
            subprocess.run([
                sys.executable, ROOT / 'tests/routes/ny_route_matrix.py',
                '--compiler', args.compiler.resolve(), '--interpreter', args.interpreter.resolve(),
                '--source', source, '--expected-stdout', oracle, '--expected-exit', '0',
                '--compiler-arg=--sdk-path', '--compiler-arg=' + str(ROOT / 'nilstd/src'),
                '--routes', routes, '--work-dir', work / language, '--strict', '--timeout', '30',
            ], cwd=work, env=env, check=True, timeout=80)
            print(f'{language}: {len(answers)} checked arithmetic results per route')


if __name__ == '__main__':
    main()
