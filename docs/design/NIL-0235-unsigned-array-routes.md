# NIL-0235: Qualify unsigned word collections across the hosted SDK

**Status:** Implemented.

## Problem

A native build of Djinn reached the `items` field in `vec<u64>` and
stopped at the unsupported array layout. A successful scalar cast or
an interpreted collection test could not establish that the full
unsigned range survived native storage and retrieval.

## Decision

Pin the compiler and runtime from NIL-0234 together. Exercise the same
high-bit and maximum words in Ny and Matrix, through growth, replacement,
nested aliases, a generic vector, optional lookup, comparison and division.
Check the generic creation, get, set and length intrinsics in Ny and
typed integer literal initialization in Matrix. Require a diagnostic for
signed and unsigned row substitutions in both directions.

## Tradeoffs

A distinct element kind keeps handle checks meaningful. Consumers with
new native objects must use a matching runtime. These fixtures establish
the unsigned 64-bit case. They do not extend raw pointers or other widths.

## Verification

After building with Djinn, run the following from the framework root.

```sh
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R 'unsigned-(arrays|scalars)|native.*runtime-abi|native-array-contract'
```

The [Ny](../../tests/language/unsigned-arrays.ny) and
[Matrix](../../tests/language/unsigned-arrays-matrix.matrix) fixtures
print `9223372036854775808` and `18446744073709551615` without a sign
change. The static and shared runtime checks cover element width,
reservation, growth and refusal of signed accesses.
