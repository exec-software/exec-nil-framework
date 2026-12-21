# Compile-time properties in Ny and Matrix

A property states a fact about the value a function returns. The compiler
checks it for every input in the declared domain, including the endpoints
of each integer type. The property disappears before NIL generation.

## An increment that can be proved

```ny
fn advance(x: i64) -> i64
    assert property(answer, answer == x + 1 when x < 9223372036854775807)
    return x + 1
end fn
```

```matrix
book examples.increment

advance receives x as number returns number
    giving answer always answer equals x plus 1 provided x is less than 9223372036854775807
begin paragraph
    give x plus 1
end paragraph
```

`answer` names the value returned on each path. Choose any identifier that
doesn't collide with a parameter. Its scope ends at the end of this
predicate. A separate clause can reuse the name. The guard can mention
only the input parameters.

Remove `when` or `provided` and its condition to try an unconditional
claim. Compilation now fails with an overflow counterexample at
`x=9223372036854775807`. Even the weaker claim that the answer equals
itself fails if the implementation can overflow inside the claimed domain.

**A guard limits the guarantee.** It places no obligation on a caller.
Calling this example with the largest signed 64-bit integer still wraps
to the smallest one. For a guarantee that applies to every call, handle
the boundary in the body and state an unconditional property.

## A total function

```ny
fn larger(x: i64, y: i64) -> i64
    assert property(answer, answer >= x and answer >= y)
    assert property(answer, answer == x or answer == y)
    if x >= y then
        return x
    end if
    return y
end fn
```

```matrix
book examples.maximum

larger receives x as number, y as number returns number
    giving answer always answer is at least x and answer is at least y
    giving answer always answer equals x or answer equals y
begin paragraph
    when x is at least y then give x end when
    give y
end paragraph
```

The first property alone would allow a function that always returned the
largest integer. The second requires it to choose an actual input. Try
swapping the two returns and inspect the counterexample.

## Check a complete program

The [Ny](../../examples/proofs/reservations.ny) and
[Matrix](../../examples/proofs/reservations.matrix) examples implement
the same seat reservation policy. Each checks five properties, including
the guarantee that an oversized request leaves an available block intact.
From the repository root with a proof-enabled compiler on the search path,
run

```sh
nilcompiler --analyze --semantic-index examples/proofs/reservations.ny
nilcompiler examples/proofs/reservations.matrix -o reservations
./reservations
```

For source declarations with properties, the JSON report includes
`reflection.properties`. Each entry has an `owner_id` pointing into
`reflection.declarations`, a source `line`, a `conditional` flag and a
`verified` flag. Treat only a successful, complete analysis as evidence.
On semantic failure every property is unverified. A false claim reports
witness inputs through the usual source diagnostics when the solver finds
a counterexample. Unsupported constructs, an impossible guard, missing
solver, timeout or inconclusive result all stop compilation, including
with `--no-typecheck`.

## What the checker understands

- Concrete free functions with an explicit `i32`, `i64` or `bool` result
  and typed immutable by-value parameters of those types. Matrix uses
  `override integer`, `number` and `boolean`. The checker rejects default
  and variadic parameters, methods, generics and foreign dispatch.
- Initialized immutable scalar locals, conditionals, early returns and
  fallthrough between branches. Every reachable path in the claimed
  domain must return. A claim can refer to inputs and the output, never
  to a local implementation detail.
- Decimal integers, booleans, comparisons, logical negation, short-circuit
  conjunction and disjunction, signed negation, addition, subtraction,
  multiplication, division and remainder. Division truncates toward zero.
  The guard must be defined for every possible input and satisfiable for
  at least one. Each predicate must be defined whenever its guard holds.
- Claims use mathematical integers. The checker proves that each reachable
  executable operation and storage conversion fits its actual width.
  For instance, adding one to `2147483647` as two `i32` operands overflows
  before promotion to `i64`. Both division and remainder reject a zero
  divisor or a quotient outside the signed range.

Calls, loops, mutation, arrays, pointers, floating point, casts, bitwise
operators and effects are outside this proof fragment. Code without a
property continues to use the normal language rules. An ordinary
`assert.equal` or a generated property test still runs as a test.

## Build support and trust

Set `-DNIL_ENABLE_PROOFS=ON` in CMake to require the Z3 development headers
and library. The default `AUTO` enables the checker when both are available.
`OFF` builds a compiler that diagnoses proof clauses as unavailable.
The POSIX SDK helper accepts the same modes via `NIL_ENABLE_PROOFS`.

This is a check of the typed source body. Its trusted components include
the frontend, the translation to constraints and Z3. The checker neither
certifies the emitted instructions nor removes runtime checks. See
[the design record](../design/NIL-0033-checked-properties.md) for limits
and the difference between a checked property and an executable test.
