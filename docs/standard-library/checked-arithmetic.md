# Checked signed integer arithmetic

Use `nil.std.math` to calculate a size, offset or capacity that must fit in a
signed 64-bit integer. Import `nil.std.core` for the `Option` patterns. All
six functions take `i64` in Ny (`number` in Matrix) and return
`Option<i64>` (`Option of number`). A valid result, including zero, is
`Option.Some`. An invalid operation returns `Option.None`.

| Ny | Matrix | Result when valid |
| --- | --- | --- |
| `checked_add_i64(left, right)` | `checked-add-i64` | Sum |
| `checked_sub_i64(left, right)` | `checked-sub-i64` | Left minus right |
| `checked_mul_i64(left, right)` | `checked-mul-i64` | Product |
| `checked_div_i64(left, right)` | `checked-div-i64` | Quotient rounded toward zero |
| `checked_rem_i64(left, right)` | `checked-rem-i64` | Remainder with the dividend's sign, or zero |
| `checked_neg_i64(operand)` | `checked-neg-i64` | Additive inverse |

The inclusive range is −9,223,372,036,854,775,808 through
9,223,372,036,854,775,807. Negating the minimum falls outside this range.
Both division and remainder reject a zero divisor and the minimum divided
by −1, because NIL requires a representable quotient for both operations.
For example, −7 divided by 3 yields −2 with remainder −1.

## Grow a capacity while doubling fits

These programs stop at the first `None` and print the last valid capacity,
`4611686018427387904`. The pattern loop evaluates the multiplication once
per attempt.

```ny
import nil.std.math
import nil.std.core

fn main() -> i32
    let mut capacity: i64 = 1024
    while let Option.Some(larger) = checked_mul_i64(capacity, 2)
        capacity = larger
    end while
    println(capacity)
    return 0
end fn
```

```matrix
book examples.capacity
read everything from nil.std.math
read everything from nil.std.core

main returns override integer begin paragraph
    variable capacity as number is 1024
    repeat while value Option.Some holding larger is checked-mul-i64 with left being capacity, right being 2
        set capacity to larger
    end repeat
    say capacity
    give 0
end paragraph
```

The [Matrix implementation](../../nilstd/src/math/checked_integer.matrix)
checks each operation before evaluating it. Ordinary arithmetic operators
retain their existing behavior. These checks run at execution time and
require no proof solver.

The [arithmetic contract](../../tests/tools/checked_arithmetic_contract.py)
compares Ny and Matrix results against Python's arbitrary-precision integers.
It covers both signs, zero, boundary products, invalid quotients, and the
transition from a successful multiplication to an empty option.
