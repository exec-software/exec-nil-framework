# Effect limits in Ny, Matrix and Hivemind

Use an effect limit to keep a calculation independent of I/O and shared
state. The limit applies to the entire direct call graph of a free function
or module-level paragraph, including helpers without annotations.

| Declaration | Permitted operations |
| --- | --- |
| `@effects(none)` | Scalar computation, local mutation, control flow and direct calls within the same limit |
| `@effects(output)` | The same operations plus printing one scalar at a time with Ny `println` or Matrix `say` |

Ny and Matrix accept the annotation spelling. Matrix also accepts
`note effects with none` and `note effects with output`. Write exactly one
limit as an unquoted symbol. A function without a declaration stays
unrestricted when called from ordinary code.

## Hivemind declarations

Use the SDK helper to encode the limit as a symbol. Ordinary annotation
strings retain their text type. The graph's separate effect links order
operations and do not declare a limit.

```python
from hive import effects, fn, show, unit

@fn(annotations=[effects("none")])
def adjust(x):
    return x + 1

@fn(annotations=[effects("output")])
def main():
    show(adjust(41))
    return 0

source = unit(adjust, main)
```

The program prints `42`. Moving the print into `adjust` violates its
limit. Use `nilcompiler --analyze` to inspect `reflection.effects`.

## Keep the calculation separate from the report

```ny
@effects(none)
fn surcharge(express: bool) -> i64
    if express then
        return 350
    end if
    return 0
end fn

@effects(output)
fn report(express: bool)
    println(surcharge(express))
end fn
```

```matrix
note effects with none
surcharge receives express as boolean returns number begin paragraph
    when express then
        give 350
    end when
    give 0
end paragraph

note effects with output
report receives express as boolean begin paragraph
    say surcharge with express
end paragraph
```

Try the full shipping examples in [Ny](../../examples/effects/shipping.ny)
and [Matrix](../../examples/effects/shipping.matrix). The base charge covers
one kilogram. At 1,001 grams a package enters the next price band. The
calculation uses an unannotated helper to count the extra half kilograms.
Insert a print in that helper and the compiler reports the call path from
the constrained calculation to the offending line.

```bash
nilcompiler --analyze examples/effects/shipping.matrix
nilcompiler --no-stdlib --output shipping examples/effects/shipping.ny
./shipping
```

Both programs print `500`, `625`, `975`, `1100`, `5250` and `-1` on
separate lines. The final value signals an invalid weight.

## What the checker follows

The declaration is an upper bound. A `none` caller cannot call a function
declared `output`, even when that implementation is currently silent.
An `output` caller may call either kind. A parallel worker and its helpers
cannot have the `output` limit. Recursive calls are allowed. The checker
visits a shared helper separately under each applicable limit and examines
both sides of a branch even if the condition is constant.

The initial profile supports the following operations.

- Copied `i32`, `i64`, `u8`, `bool` and `f64` parameters and initialized
  scalar locals. A function may return a scalar or no value.
- Arithmetic, comparisons, bitwise operations, scalar casts, assignments to
  locals, conditionals, ordinary loops, counted ranges, scalar statement
  matches and switches.
- Direct calls to uniquely resolved, nongeneric source functions with the
  same restrictions. This includes source interfaces in imported NIL
  libraries and calls across the two languages.

The checker rejects globals, including constants, reference parameters,
default or variadic parameters, text, arrays, aggregates, pointers, closures,
indirect calls, method dispatch, allocation, fault handling, inline assembly,
clocks, external providers and general I/O. When global initialization
is required, place the limit on a helper called by `main`. The entry point
itself must perform that initialization.

## Build and review

[`--effects`](../tools/index.md#language-feature-switches) is enabled by
default. `--no-effects` rejects declarations of effect limits, including
imported ones. `--no-typecheck` cannot suppress the check. A solver is
unnecessary. Combining an effect limit with a [proof contract](properties.md)
still requires the proof checker.

`nilcompiler --analyze` reports declared limits in `reflection.effects` with
`owner_id`, `line`, `limit` and `verified`. The owner ID indexes
`reflection.declarations`. A failed semantic check withholds verification.
The original annotation also appears in `reflection.annotations`.

NIL retains the declaration in function metadata. Lowering and loading
check the reachable helpers, calling conventions, permitted operations and
local storage again. Only the ordinary parallel worker set is submitted
for worker-specific native lowering.

An effect limit does not establish termination, freedom from arithmetic
errors or mathematical correctness. A function can still divide by zero
or loop forever. An effect limit also cannot sandbox arbitrary code loaded
elsewhere in the process.

## Inspect named dependencies

Use [service reports](../tools/testing.md#select-test-providers-and-trace-services)
to trace possible calls from an entry point. A report includes declared
services and the wall clock. It cannot establish an effect limit. You can
combine `@service("shop.price")` with `@effects(none)`. The compiler then
checks the active implementation against that limit on every build,
including when a test supplies a replacement.
