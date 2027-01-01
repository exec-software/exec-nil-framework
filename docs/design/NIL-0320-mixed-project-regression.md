# NIL-0320: Exercise the mixed application as a compiler fixture

**Status** Implemented in the development SDK.

## Problem

The [mixed application](../../examples/projects/hello-mixed/nil.project.nildata)
failed during both host and target checks. Its Ny function has the same
name as its module. Generated platform examples used distinct names and
passed without revealing that difference.

## Decision

Pair [NIL-0319](README.md) with coverage in the existing named-argument
and imported-function tests. Copy the checked-in Ny module and read the
actual Matrix entry from the example. Check semantic analysis, text and
binary NIL execution and the native route. Exercise incorrect labels
and reordered arguments. Also test an immutable callback in text and
binary NIL. Native code generation still rejects first-class function
values, so the native cases use direct calls. Use both languages to check ambiguity,
explicit selection and lexical shadowing.

## Tradeoffs

The test is coupled to the example's public greeting. A deliberate
change to that example must update the expected output. Keeping the
example under test prevents an independent fixture from drifting away
from the code developers actually run.

## Verification

```sh
ctest --test-dir .execute/djinn-void/cmake --no-tests=error --output-on-failure \
  -R '^(nil[.](imported-functions|module-alias|platform-builds)|matrix[.]named-arguments)$'
cd examples/projects/hello-mixed
nilbuild check --cfg-target=linux/x86_64
nilbuild run
nilbuild run --target native
nilbuild build --target object --cfg-target=linux/x86_64
```

Use a matching Linux x86-64 development SDK for these commands. Both
runs should print `Hello from Ny and Matrix`. The target object should
link with the same runtime and produce identical output.
