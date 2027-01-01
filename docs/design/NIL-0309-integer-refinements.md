# NIL-0309: Share checked integer ranges across NIL languages

**Status** Implemented in the development SDK.

## Problem

A parser may read an object length at runtime and pass it across a
language boundary. The consumer needs the same range guarantee that a
literal in its own source receives. This is the first refinement experiment
from the [Blood comparison](../../notebook/2026-12-31-blood-and-nil.md).

## Decision

Pin the compiler and project driver together. Use the same record
declaration, optional fallible constructor and feature switch for Ny,
Matrix and Hivemind. Preserve the existing record and Option layout.
See the [component records](README.md) for compiler checks in NIL-0307
and project cache identity in NIL-0308.

The [language guide](../language-reference/types.md#checked-integer-ranges)
uses an object length from 0 through 4096. For input from a caller, the
generated helper returns Some of the checked record or None. A helper
never clamps an invalid value. Static errors include a suggestion to use
the helper when the input is known only at runtime.

## Tradeoffs

An explicit record gives values a distinct identity and keeps the change
independent of the solver and backend. It costs a field access to recover
the integer. This first form handles a closed interval on a single signed
64-bit integer. It does not carry proofs through arithmetic or implement
user-defined predicates. Precompiled consumers must use a compiler that
understands the annotation when building checked interfaces.

## Verification

From a recursive checkout with the pinned units available, run the following.

```sh
./djinn check --offline
cmake --build .execute/djinn-void/cmake --target nilcompiler niltest nilbuild nilassembler nilinterpreter nillinker
ctest --test-dir .execute/djinn-void/cmake --no-tests=error --output-on-failure -R '^(nil[.](refinement-.*|feature-options)|nilbuild[.]feature-project-options)$'
```

Compare strict VM and native output with LLVM enabled. Exercise both
directions of Ny and Matrix imports, Hivemind graphs, source and binary
interfaces, signed endpoints and alias construction. Invalid programs
must leave the previous artifact intact, including with `--no-typecheck`.
