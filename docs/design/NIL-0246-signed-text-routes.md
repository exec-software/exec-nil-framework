# NIL-0246: Check signed integer text casts across Ny and Matrix

**Status:** Implemented for interpreted and native applications.

[NIL-0249](NIL-0249-portable-scalar-casts.md) supersedes the native text-to-number rejection below.

## Problem

The native cast test required `12 as text` to fail. That expectation also
prevented an ordinary Matrix workspace listing from composing a label with
a signed file size. Printing a number alone cannot show whether the
application obtained a usable text value.

## Decision

Adopt the compiler's NIL-0245 lowering for signed decimal text. Extend
the [cast contract](../../tests/tools/cast_contract.py) with both ends of
the 32-bit and 64-bit signed ranges in Ny and Matrix. Concatenate each
converted value with text and require exact output on each route.
Include a literal to cover the previous rejection. Format the Matrix
renderer’s RGB triples using the same casts for every pixel.

Preserve the native rejections for text-to-number conversions and test
Boolean and floating-point casts to text independently. Rejected compilations
must leave an existing output unchanged.

## Tradeoffs

Applications that build native code from saved NIL need to regenerate it
from source. Decimal integers have the same spelling as formatted strings.
Boolean and floating-point casts keep the separate formatting contract
described by [NIL-0014](NIL-0014-formatted-text.md). Unsigned conversions
continue to follow [NIL-0049](NIL-0049-unsigned-scalars.md).

## Verification

After building with Djinn, run the cast suite from the framework checkout.

```sh
ctest --test-dir .execute/djinn-void/cmake --output-on-failure -R '^ny[.]cast-contract$'
```

The test exercises textual and binary NIL, plus bundles on non-Windows
hosts. LLVM builds also run native executables and JIT. Both languages
must preserve the minus sign and all decimal digits at each signed limit.

Run `python3 validation/matrix-3d/scripts/validate.py` with `NIL_SDK` set
to a sealed build. Check that all eight PPM outputs agree with the
independent pixel calculation and with one another.
