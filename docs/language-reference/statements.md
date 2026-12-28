# Statements

Statements are instructions that perform actions but don't produce values.

## Variable Declarations

### Immutable Binding
```ny
let x = 42
let name = "Ny"
let items = [1, 2, 3]
```

### Mutable Binding
```ny
let mut counter = 0
counter = counter + 1
```

### Constant
```ny
const MAX_SIZE = 100
```

### Definite assignment

A local binding may omit its initializer, but every reachable path must assign
it before a read. This is checked before either backend runs, including in
Matrix source. Diagnostics identify the read and the declaration line.

```ny
let mut result: i32
if ready then
    result = 1
else
    result = 2
end if
println(result)
```

An unknown-condition loop may run zero times. A loop body therefore does not
by itself initialize a value used afterward. Early returns, breaks, continue,
short-circuit expressions and typed fault/recover paths participate in the
analysis. Literal `true`/`false` conditions are recognized; arbitrary computed
conditions and effects of calls or alias writes are not inferred. Taking an
address or reading through an array/record receiver requires that binding to
be initialized. Global initialization follows its separate module contract.

Unguarded arms covering both booleans, every variant of the checked enum type,
or an irrefutable tuple pattern can establish complete match coverage. Guarded
and incomplete matches still need a path that initializes the value. Later
guarded and tuple arms are supported, as well as the first arm.

## Assignment

```ny
x = 10
object.field = new_value
array[0] = value
```

## Control Flow Statements

### If Statement
```ny
if x > 0 then
    println("positive")
elseif x < 0 then
    println("negative")
else
    println("zero")
end if
```

### Match Statement
```ny
match value
    1 -> println("one")
    2 -> println("two")
    _ -> println("other")
end match
```

### Switch Statement

`switch` dispatches by equality and automatically falls through into later
case bodies. Use `break` to leave it in Ny, or `stop switching` in Matrix.
See [switch statements and expressions](switch.md) for labels, scopes,
value-producing exits, and loop interactions.

### While Loop
```ny
let mut i = 0
while i < 10
    println(i)
    i = i + 1
end while
```

### Loop invariants

In a function with an [input requirement or result guarantee](properties.md),
place each invariant immediately after the condition of a top-level
`while` loop. Ny uses `assert property(predicate)` without a result name.
Matrix uses `always predicate` after `repeat while`.

```ny
pub fn first_negative(items: array<i64>) -> i64
    assert property(found, found >= 0 and found <= items.len())
    assert property(found, found == items.len() or items[found] < 0)
    let mut index: i64 = 0
    while index < items.len()
        assert property(index >= 0)
        assert property(index <= items.len())
        if items[index] < 0 then
            return index
        end if
        index = index + 1
    end while
    return index
end fn
```

The compiler checks both invariants before the first test, even for an
empty array. It then considers any iteration starting with those facts.
The condition makes the upper bound strict for the read. Each path back
to the condition must restore the invariants and move the integer counter
strictly in the direction implied by the leading comparison. An early
return must satisfy the function's result claims.

The loop may update mutable integer locals declared at function level.
The input array stays read-only. See the complete [Ny](../../examples/proofs/scan.ny)
and [Matrix](../../examples/proofs/scan.matrix) programs. The result claims
cover the length sentinel and the sign of a matched value. Establishing
that all earlier elements are nonnegative would require a stronger proof.

### While a variant matches

Use a pattern loop to read an optional value until the producer returns
`Option.None`. For a function `next` returning `Option<i32>`, Ny accepts

```ny
while let Option.Some(item) = next()
    println(item)
end while
```

The Matrix form combines the ordinary `value … is` binding with the
`holding` pattern used in a `consider` arm.

```matrix
repeat while value Option.Some holding item is next with nothing
    say item
end repeat
```

The loop evaluates the expression once before each iteration. A matching
variant enters the body and binds its payload for that iteration only.
A mismatch ends the loop, including on the first test. A `continue` or
`continue repeating` evaluates the expression again. A `break` or
`stop repeating` leaves the loop without another evaluation.

Use a qualified variant name such as `Status.Idle` or `Status.Ready`.
A loop can bind one payload or ignore it with `_`. A variant without
a payload cannot bind one. Bare names and nested patterns are rejected.
The first mismatched value is consumed. Use an explicit `match` or
`consider` when the other variant carries an error you need to handle.

### For Loop
```ny
for item in items
    println(item)
end for

for i in range(0, 10)
    println(i)
end for
```

### Infinite Loop
```ny
loop
    if done then
        break
    end if
    # do work
end loop
```

### Break and Continue

`break` leaves the nearest loop or switch. `continue` always targets the
nearest loop. Inside a switch expression, `break value` yields its result;
an intervening loop prevents that value-bearing exit from reaching the switch.

```ny
for item in items
    if skip then
        continue
    end if
    if found then
        break
    end if
end for
```

## Return Statement

```ny
fn add(a: i32, b: i32) -> i32
    return a + b
end fn
```

## Faults and Cleanup

Synchronous fault handling uses `attempt`, typed `fault` handlers, `recover`
cleanup and `raise`. See [faults and cleanup](faults.md) for exact matching,
opaque catch-all tokens, return/loop cleanup and fatal-error boundaries.

## Expression as Statement

Any expression can be used as a statement (value is discarded):
```ny
println("hello")  # function call
x + y            # arithmetic
foo()             # method call
```

Bindings inside a branch or loop have lexical storage separate from the
enclosing scope. A standalone `do`-block syntax is not part of the executable
contract described here.

## Import Statement

```ny
import nil.std.core
import delivery.{Packet, select}
namespace api = delivery
```

## Module Declaration

```ny
module my.tools

# module contents
```

## Package Declaration

```ny
package my.library

pub use delivery.{Packet, select}
```

See [re-exports and public type aliases](modules.md#re-exports).
