# Compile-time properties in Ny and Matrix

A property states a fact about the value a function returns. An input
requirement states what callers must establish. The compiler checks each
property over the full declared domain, including the endpoints of each
integer type. The predicates disappear before NIL generation.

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

## Proving a caller meets a requirement

Use an input requirement when a function relies on a fact about its
arguments. The compiler checks the body for every input meeting the
requirement. It also checks that each direct source call supplies
acceptable arguments.

```ny
fn advance(x: i64) -> i64
    where (x < 9223372036854775807)
    assert property(answer, answer == x + 1)
    return x + 1
end fn

fn advance_or_keep(x: i64) -> i64
    assert property(answer, answer >= x)
    if x == 9223372036854775807 then return x end if
    return advance(x)
end fn
```

```matrix
book examples.checked

advance receives x as number returns number
    requires x is less than 9223372036854775807
    giving answer always answer equals x plus 1
begin paragraph
    give x plus 1
end paragraph

advance-or-keep receives x as number returns number
    giving answer always answer is at least x
begin paragraph
    when x equals 9223372036854775807 then give x end when
    give advance with x
end paragraph
```

The early return proves the call is safe. Delete it and compile again.
The error points to the call and identifies `x=9223372036854775807`.
Making the caller's return guarantee conditional would still leave the
bad call reachable.

Write each requirement before any result clauses. Requirements apply in
order. For example, `where (x != 0)` can make division by `x` safe in the
next requirement. The conjunction must admit at least one input. A
function with only input requirements still has to return safely on its
whole admitted domain.

A checked body can call another checked function directly. The
checker follows branches, short-circuit conditions, nested calls and
argument conversions. It uses the selected function's actual body. The
callee and its requirements can come from a different language or an
imported NIL library. Clause expressions can read an array length or element. They cannot
call a user function. Recursive calls are unsupported.

Ordinary code can call `advance(41)` because the argument is a closed
expression. For a runtime value, call the total wrapper
`advance_or_keep(x)` or give the caller a contract and prove its path to
the call. A function with requirements cannot be passed as a callback
or parallel worker. In units containing requirements, calls through
variables need a function type. The interpreter uses a direct-call marker
to prevent a text value from selecting a restricted function as a callback.
It never evaluates the input predicates at runtime.

The [Ny packet example](../../examples/proofs/calls.ny) and
[Matrix packet example](../../examples/proofs/calls.matrix) show a
two-argument contract. The wrapper returns zero for malformed lengths
and subtracts the header only when both requirements hold.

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

## Proving a scan stays in bounds

The [Ny](../../examples/proofs/scan.ny) and [Matrix](../../examples/proofs/scan.matrix)
scans return an index or the array length. The length means the search
reached the end. To read the result safely, check the sentinel first.

```ny
assert property(found, found >= 0 and found <= items.len())
assert property(found, found == items.len() or items[found] < 0)
```

```matrix
giving found always found is at least 0 and found is at most (the length of items)
giving found always found equals (the length of items) or (items at found) is less than 0
```

Short-circuit evaluation matters here. Reversing the operands of `or`
tries to read past the end on an empty array. Moving a bounds check
after a read also fails in a requirement, a guard or a loop invariant.

A [loop invariant](statements.md#loop-invariants) records a fact at the
point where the loop tests its condition. Place `assert property(index >= 0)`
in Ny or `always index is at least 0` in Matrix immediately after the loop
header. Add more facts in the same way. Each must hold on entry, including
when the body never runs. The compiler then checks an arbitrary iteration
starting with those facts. It checks every read, assignment and return.
Every path back to the test must preserve the facts and move the counter
strictly in the direction of the leading comparison. The fixed integer
width and overflow checks rule out an infinite sequence of such steps.

Try changing `index < items.len()` to `index <= items.len()`. The final
iteration would read `items[items.len()]`. Try removing the increment
instead. All reads are still in bounds, but the proof of progress fails.
A witness about an arbitrary iteration can point to a state allowed by
a weak invariant. It need not describe a run from the actual initializer.

Lengths range from zero through the signed 64-bit maximum. Use an `i64`
counter (`number` in Matrix), or constrain the length to fit the counter.
An `i32` counter can overflow at 2147483647 if the length is 2147483648.
Safety applies to every admitted input for array and loop proofs, even
when the return guarantee has a guard.

These examples prove that the result is the length or an in-bounds
index holding a negative value. They do not prove that all earlier
elements are nonnegative. The [scan tests](../../tests/tools/scan_contract.py)
compare the first match against an independent calculation.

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
nilcompiler --analyze --semantic-index examples/proofs/calls.matrix
nilcompiler examples/proofs/calls.ny -o packets
./packets
```

For source declarations with properties, the JSON report includes
`reflection.properties`. Each entry has an `owner_id` pointing into
`reflection.declarations`, a source `line`, a `conditional` flag and a
`verified` flag. Input requirements appear in `reflection.preconditions`
with the same ownership, location and verification fields. Invariants in
`reflection.invariants` also identify their loop with `loop_line`. Treat
only a successful, complete analysis as evidence.
On semantic failure every clause is unverified. A false claim reports
witness inputs through the usual source diagnostics when the solver finds
a counterexample. Unsupported constructs, an impossible guard, missing
solver, timeout or inconclusive result all stop compilation, including
with `--no-typecheck`.

## Review a contract change

Use [proof records](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/tools/proof-records.md) to compare the promises
made by two revisions. For example, changing `answer == x` to `answer >= x`
weakens the guarantee even if the function still returns `x`. The comparison
keeps the result free to detect this difference. Replay separately checks
the source snapshot and asks a second solver to check the exact obligations.

## What the checker understands

- Concrete free functions with an explicit `i32`, `i64` or `bool` result
  and typed immutable by-value parameters of those types. Matrix uses
  `override integer`, `number` and `boolean`. Parameters may also be
  read-only `array<i64>` values (`array of number`). The checker rejects default
  and variadic parameters, methods, generics and foreign dispatch.
- Initialized immutable scalar locals, conditionals, early returns and
  fallthrough between branches. Every reachable path in the claimed
  domain must return. A claim can refer to inputs and the output, never
  to a local implementation detail.
- Top-level `while` or `repeat while` loops with invariants. Their bodies
  can update initialized mutable integer locals declared at function
  scope. A leading integer comparison identifies a counter. Extra tests
  can follow it with `and`. Multiple sequential loops are allowed.
- Reads from a named array input. A direct call can pass that input
  onward or supply a typed array literal of supported expressions.
  An untyped callback or a wildcard cannot establish the array type.
  Bind a scan result once and reuse it. Separate calls can have different
  symbolic results consistent with the same invariants.
- Decimal integers, booleans, comparisons, logical negation, short-circuit
  conjunction and disjunction, signed negation, addition, subtraction,
  multiplication, division and remainder. Division truncates toward zero.
  The guard must be defined for every admitted input and satisfiable for
  at least one. Each predicate must be defined whenever its guard holds.
- Claims use mathematical integers. The checker proves that each reachable
  executable operation and storage conversion fits its actual width.
  For instance, adding one to `2147483647` as two `i32` operands overflows
  before promotion to `i64`. Both division and remainder reject a zero
  divisor or a quotient outside the signed range.

Indirect calls, nested and pattern loops, `break`, `continue`, array writes,
pointers, floating point, casts, bitwise operators and effects are outside
this proof fragment. An ordinary
`assert.equal` or a generated property test still runs as a test.

## Build support and trust

Set `-DNIL_ENABLE_PROOFS=ON` in CMake to require the Z3 development headers
and library. The default `AUTO` enables the checker when both are available.
`OFF` builds a compiler that diagnoses proof clauses as unavailable.
The POSIX SDK helper accepts the same modes via `NIL_ENABLE_PROOFS`.

At compile time, [`--proofs`](../tools/index.md#language-feature-switches) is
the default. `--no-proofs` rejects units with proof obligations, including
imported contracts. It cannot turn a checked promise into an assumption.
Proof recording remains an explicit analysis request.

This is a check of the typed source body. Its trusted components include
the frontend, the translation to constraints and Z3. The checker neither
certifies the emitted instructions nor removes runtime checks. See
[the design record](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/design/NIL-0033-checked-properties.md) for limits
and the difference between a checked property and an executable test.
