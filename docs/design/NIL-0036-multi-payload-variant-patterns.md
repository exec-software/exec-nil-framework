# NIL-0034: A multi-payload variant binds a tuple that cannot be read

**Status:** Proposed
**Date:** 2026-12-22
**Found by:** building `lambda.lattice.operation` in exec-lambda

## The gap

An enum variant with two payloads can be declared and constructed. Matching it
with two names is refused clearly. Matching it with **one** name type-checks,
and then the binding cannot be used.

```ny
enum Op
    Two(text, i32)
end enum
```

The two-name pattern is refused, and well:

```ny
match o
    Op.Two(a, b) -> println(a)
end match
```

```
line 8: match pattern is unavailable: NIL only lowers qualified variants with
zero payloads or one variable/wildcard payload (split or simplify this
constructor pattern until structured payload matching is implemented)
```

That message is a good refusal. It names the limit, and it says what to do.

The one-name pattern is the problem:

```ny
match o
    Op.Two(pair) ->
        let name = pair.0      # type-checks
        println(name)
end match
```

The type checker gives `pair` the type `(text, i32)` and accepts `pair.0`.
Interpreted, it then fails at run time:

```
[DEBUG] GET_FIELD failed. Field: 0, Type Index: 0
```

Natively it does not lower at all:

```
nilassembler: native lowering failed
```

So the same construct is accepted by one stage and refused by both of the
stages after it, which is the one combination that costs a caller real time:
the error arrives with no source line, at run time, in a program that type-
checked.

## Why it matters more than the feature itself

Structured payload matching is a feature, and a reasonable thing not to have
yet. The gap here is not the missing feature -- it is that the compiler already
knows how to say so, clearly and at the right stage, and does not say it on
this path.

`Op.Two(a, b)` is told the truth immediately. `Op.Two(pair)` is told nothing
until it runs. The remedy is not to implement tuple payloads; it is to make the
second path refuse like the first.

## Proposal

Refuse a single-name pattern bound to a multi-payload variant **at type-check
time**, reusing the existing message. Something like:

```
match pattern is unavailable: variant 'Op.Two' carries 2 payloads, and NIL
lowers zero or one; give it one payload -- a struct holding both -- or split
the variant
```

Naming the struct workaround in the message matters, because it is what the
caller should do and it is not obvious from "unavailable". A variant carrying
one struct works on both routes today, verified: declared, constructed, matched
and read, with identical output interpreted and native.

Implementing real tuple payloads later makes this refusal unnecessary. Until
then, a clear refusal at the right stage costs one check and saves the debug
session.

## Workaround, which is also just better

Give the variant one struct.

```ny
struct CellValue
    cell: text
    value: i32
end struct

enum Operation
    SetArrangement(CellValue)
end enum
```

exec-lambda does this, and not only to route around the gap: at the call site
`CellValue { cell: "root", value: 2 }` says which number is which, and
`("root", 2)` does not. Whatever happens to tuple payloads, named fields are
the better spelling for an operation whose payloads are not obviously ordered.
