# NIL-0039: Tree matching constructors in the Hivemind authoring library

**Status:** Implemented in `hive/hvb.py`. No wire change: these constructors
emit the same bytes the format already defined, and the compiler is untouched.

**Scope:** The Python authoring library only. Graph v1 still has no match or
switch instruction, and this record does not propose one.

## Problem

Hivemind's scope statement tells an author to use tree declarations for the
constructs graph v1 does not cover, naming "structural pattern matching,
queries and markup". Two of those three had constructors in `hive.hvb`:
`query` and `markup`. Pattern matching did not.

So the documented path around the documented gap required hand-encoding
`0x80` through `0x87`, including which nodes are composite and which are
leaves, and which arm payload each selector expects — a match statement takes
`pattern guard? stmt`, a match expression `expr guard? expr`, and a switch
`label? block`. Getting that wrong does not produce a clear error. Encoding
an `identifier` with the generic composite helper appends a close byte that
silently terminates the enclosing node, and the reader reports the failure
several bytes later, at the construct that ran out of operands.

The repository's own test suite is the evidence: `tests/hive/patterns.py`
carried private `arm`, `pattern`, `guard` and `stop` helpers, because the
library it tests could not build the thing under test.

This matters more for Hivemind than it would elsewhere. The format exists so
that a machine author never has to be correct about punctuation it cannot
see. Requiring hand-assembled opcode bytes for one construct reintroduces
exactly the class of error the binary form was meant to remove.

## Decision

Add to `hive.hvb`, mirroring the wire rather than abstracting over it:

| Constructor | Wire | Result |
| --- | --- | --- |
| `match(target, *arms)` | `0x80` | `Expr` |
| `match_stmt(target, *arms)` | `0x81` | statement bytes |
| `switch(target, *arms)` | `0x82` | `Expr` |
| `switch_stmt(target, *arms)` | `0x83` | statement bytes |
| `case(*parts)` | `0x84` | arm bytes |
| `pattern(*parts)` | `0x85` | pattern bytes |
| `guard(test)` | `0x86` | guard bytes |
| `stop(value=None, *, switch=False)` | `0x87` | statement bytes |

Three rules make the surface predictable:

**A selector emits its target; an arm does not emit its parts.** The target of
a match or switch is always an expression, so `match(7, ...)` is unambiguous.
An arm's parts are not: a literal label, a pattern and a block are different
node kinds that cannot be inferred from a host value. Parts are therefore
encoded nodes, and a host value needs an explicit `emit`. A literal label is
never guessed at.

**Arms accept an `Expr`.** Expression constructors return `Expr`, including
`match` and `switch` themselves, so a switch nested in a match arm composes
without the caller reaching for `.data`. `Expr` unwrapping is unambiguous
where emitting an arbitrary host value is not, which is why one is automatic
and the other is not.

**`stop` is the switch exit, and `break_` stays the loop exit.** A switch
expression yields its value through `stop(value, switch=True)`. A switch arm
inside a loop keeps both exits available and distinguishable.

## Alternatives considered

A higher-level shape such as `switch(target, {label: block}, default=block)`
was rejected. `hive.hvb` is a binary-syntax constructor library, and its value
is that a reader can map a call to the bytes it produces. Reordering or
inferring arms would make the library a small compiler with its own failure
modes, in front of a checker that already reports precise errors.

Adding a graph instruction for matching was also rejected, as a much larger
decision about region structure and pattern binding in a numbered graph. The
calling path from a graph body to a tree declaration in the same unit already
works and is tested, so nothing is blocked while that question stays open.

## Verification

`tests/hive/patterns.py` now builds every live fixture through these
constructors: a match statement over an enum with a payload binding and a
guard, a match expression whose arm returns a nested switch expression, a
switch statement with fallthrough and an explicit exit inside a loop, and a
tuple pattern built from the existing `tuple_` constructor. The suite compiles
and runs its program on the VM and native routes, so the constructors are
byte-equivalent to the hand-encoded fixtures they replaced — the test would
fail on any difference.

Ten raw encodings remain in that file on purpose. They are rejection fixtures:
an invalid `stop` kind byte, an empty guard, a switch with two defaults, a
pattern holding a call. Those are bytes these constructors will not build,
and asserting that the reader refuses them is the point of keeping them raw.
