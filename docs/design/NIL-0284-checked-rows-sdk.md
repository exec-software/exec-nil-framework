# NIL-0284: Ship checked row fills for Ny, Matrix and Hivemind

**Status** Implemented December 30, 2026.

## Problem

Stillwater spends more VM instructions dispatching its rectangle loop
than it spends on any other graph. A vertical line pays for a loop and a
call for each single pixel. A failed final call can leave part of the
rectangle drawn. A general solution also has to preserve padding between
rows and the identity of shared array elements.

## Decision

Pair the compiler and runtime described in NIL-0282 with the standard
library declaration in NIL-0283. A single Matrix declaration serves all
three languages. These calls fill two spans of two elements with the
value 9, leaving indices 0 and 3 untouched in a six-element array.

```ny
try_fill_rows<i32>(pixels, 1, 2, 2, 3, 9)
```

```matrix
try-fill-rows of override integer with items being pixels, offset being 1, width being 2, rows being 2, stride being 3, item-value being 9
```

```python
call("nil::std::collections::try_fill_rows", pixels, 1, 2, 2, 3, 9)
```

Stride measures the distance between row starts in elements. The
function returns false without writing if any row would exceed the
array or the stride is smaller than the width. Width and row count
must be nonnegative. An empty selection still requires a valid stride
and an offset from zero through the array length.

## Tradeoffs

The graph and binary formats stay unchanged. The new call requires a
matching interpreter, profiler and native runtime. Keep older target
kits on their supported operations until their runtime and library
can move together. Contiguous fills retain their existing public API.

A profile counts one VM operation per fill. It cannot count the work
of each store inside that operation. Measure time separately on the
same host and compare output bytes when evaluating a renderer.

## Verification

```sh
./djinn setup --offline
./djinn package --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure -R 'ny.native-array-contract|ny.routes.checked-array'
```

The route fixtures cover empty and padded layouts, a short last row,
signed extremes, compact bytes and aliases of nested arrays and records.
The graph test checks concrete typed instructions and runs text and
binary NIL. Native tests cover direct operations and annotated wrappers.
Ny and Matrix run through the VM, both bundle paths, LLVM JIT and AOT.
