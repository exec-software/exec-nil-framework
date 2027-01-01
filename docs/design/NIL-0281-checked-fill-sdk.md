# NIL-0281: Ship a common checked array fill for all three frontends

**Status** Implemented December 30, 2026.

## Problem

Stillwater draws clipped rows and clears its animation mask. Per-pixel
stores made this the largest part of the VM instruction count. The
Matrix standard library already exposed the correct window and alias
semantics. The compiler lost generic parameters on a bodyless Matrix
paragraph, which prevented preserving that API as an intrinsic.

## Decision

Pin the compiler and standard library together. NIL-0279 defines the
typed operation and preserves Matrix generic parameters. NIL-0280
binds the existing public function to it. The following three calls
use the same offset and count.

```ny
try_fill_range<i32>(pixels, first, width, color)
```

```matrix
try-fill-range of override integer with items being pixels, offset being first, count being width, item-value being color
```

```python
call("nil::std::collections::try_fill_range", pixels, first, width, color)
```

Check the boolean before proceeding. An invalid window leaves the array
unchanged. A valid one reuses the existing storage, including compact
bytes and shared record and array handles.

## Tradeoffs

Keep the existing graph and binary encodings. Programs using the new
intrinsic require an updated VM or native runtime. Rebuild embedded VM
tools such as the profiler alongside the compiler. Older target kits
can keep their matching standard library and runtime together. Their
Matrix loop remains correct, with its original cost.

A profiler now attributes an entire fill to one VM operation. Measure
time independently to estimate the cost of the underlying stores.

## Verification

```sh
./djinn setup --offline
./djinn package --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure -R 'ny.native-array-contract|ny.routes.checked-array'
```

The graph caller checks the exact emitted element types in textual NIL
and runs text and binary NIL under strict bounds. Matrix and Ny callers
exercise the interpreter, bundles, JIT and native executable. Test
malformed metadata, signed limits, the empty suffix and rejected partial
overlaps, plus identity through aliases of compact and structured arrays.
