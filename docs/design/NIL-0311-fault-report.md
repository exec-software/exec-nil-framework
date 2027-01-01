# NIL-0311: Compare escaping faults with actual execution

**Status** Implemented in the development SDK.

## Problem

A caller needs to see faults that can leave a dependency, including
through mixed-language calls. Listing declarations or searching for a
raise cannot tell the caller what a handler or cleanup consumes.

## Decision

Ship the compiler's [NIL-0310 query](README.md) with the SDK and document
the [report contract](../language-reference/faults.md#inspect-escaping-faults).
Keep the report separate from normal builds. Use production code and
the chosen source target. Compare per-function results with execution
across Ny, Matrix and Hivemind, including calls between languages.

## Tradeoffs

The query needs lowering, but requires neither LLVM nor a running guest.
The initial interface reports inferred possibilities and unknown calls.
It adds no mandatory declaration syntax. Results refer to concrete
functions in the selected build. An isolated worker has its own summary.

## Verification

Run the following in a testing-enabled Djinn build.

```sh
ctest --test-dir .execute/djinn-void/cmake -R '^nil[.]fault-report' --no-tests=error --output-on-failure
```

The cross-language fixtures rethrow a saved token, execute cleanup, and
either handle the original fault or let it leave the entry point. Verify
the type reported by the compiler against the uncaught diagnostic on the
strict VM and, when available, the native route. A failed report must
leave the previous artifact intact.
