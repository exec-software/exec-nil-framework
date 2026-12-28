# NIL-0036: Infer the enum owner before binding variant payloads

**Status:** Accepted and implemented
**Date:** 2026-12-22, revised 2026-12-27
**Found by:** Building `lambda.lattice.operation` in exec-lambda

## Problem

A dotted constructor lost the enum owner when the checker visited the call.
For example, `let o = Op.Two("first", 42)` gave `o` the type `any`, while
`let o: Op = Op.Two("first", 42)` and `let o = Op::Two("first", 42)` both
kept the declaration identity. The difference reached both the editor and
the generated NIL.

A single-name pattern then passed analysis and failed on `pair.0` in the
interpreter. Two names passed analysis but emission lacked the schema needed
to unwrap both fields. The original proposal was to reject the single-name
pattern. The explicit controls showed that the existing checker and emitter
already knew how to bind the two fields when given a concrete owner.

## Decision

Keep the resolved static receiver of a concrete enum variant through call
checking. For an unannotated binding initialized by a generic constructor,
use the supplied type arguments or infer them from matching payload types.
Repeated occurrences of a parameter must agree. Preserve an explicit
destination, including the width of numeric payloads.

Constructor checks, inference and pattern binding share the same distinction
between separate payload fields and a single tuple field. The checked type
feeds the existing NIL variant instructions on every route.

```ny
enum Op
    Two(text, i32)
end enum

fn main() -> i32
    let o = Op.Two("first", 42)
    match o
        Op.Two(name, amount) -> println(amount)
    end match
    return 0
end fn
```

This prints `42`. A wildcard may discard either field. Writing
`Op.Two(pair)` reports that the pattern needs two payloads during checking.
A variant declared with one `tuple<text, i32>` payload still takes one
binding. A named record is another useful choice when fields need names
at the construction site.

## Tradeoffs

Inference is local to the fresh constructor. An arm such as `Result.Ok(42)`
cannot determine the error type, so use an explicit destination when the
whole generic schema is needed. Matrix shares the checker and its `holding`
pattern still binds one field. Matrix callers can pass a multi-field value
to a Ny function that matches each field. This decision adds no syntax and
changes no NIL format or runtime ABI.

## Verification

Run `ctest --test-dir <build> -R '^ny\.qualified-enum-contract$' --output-on-failure`.
The contract checks semantic types for Ny and Matrix, including inferred
generic variants and an explicitly widened payload. It runs the interpreter on
textual and binary NIL, both bundled forms and, with LLVM enabled, JIT
and native execution. Wrong pattern counts, missing constructor fields and
conflicting type arguments must fail analysis and compilation while leaving
an existing output artifact intact.
