# NIL-0288: Ship a shared BGR24 packer for Ny, Matrix and Hivemind

**Status** Implemented December 30, 2026.

## Problem

A 512 by 288 Stillwater frame spent 16,241,339 VM instructions in its
writer. Enlarging each pixel threefold made the graph visit nine times
as many output pixels. A reusable image conversion must leave the file
header, storage lifetime and publication policy with the application.

## Decision

Pair the typed operation in NIL-0286 with the Ny raster declaration in
NIL-0287. Import the concrete raster source and call the public image
module. For pixels `[0x112233, 0xa0b0c0]`, these calls write the six
bytes `33 22 11 c0 b0 a0` starting at byte 1 of an existing buffer.

```ny
import nil.std.image.raster
# Inside a function
let ok = nil::std::image::try_pack_bgr24(pixels, 2, 1, 1, output, 1)
```

```matrix
read nil.std.image.raster
!!! Inside a paragraph
value packed is nil.std.image::try-pack-bgr24 with pixels, 2, 1, 1, output, 1
```

```python
# Include link("nil.std.image.raster") in the Hivemind unit.
check(call("nil::std::image::try_pack_bgr24", pixels, 2, 1, 1, output, 1))
```

Require positive width, height and integer scale. Each source pixel
contributes a square of that scale. The high byte is ignored. A negative
offset or insufficient space in either array returns false before the
first write. Prefix and suffix bytes stay untouched.

## Tradeoffs

The VM profiler counts the pack as one operation, although the runtime
still writes every output byte. Measure unprofiled process time separately.
Other channel orders, padding and alpha require other encoders. The graph
and binary formats do not change. Programs using the new call require the
matching compiler, runtime and standard library. Older mobile kits can
continue to build sources that do not import the new operation.

## Verification

```sh
./djinn setup --offline
./djinn package --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure -R 'pack-bgr24|raster-info'
```

Verify Ny and Matrix in both VM representations, both bundles, JIT and
native builds. Exercise Hivemind, direct NIL and annotated wrappers.
Check a signed input pixel, repeated rows and columns, compact bytes,
a one-byte-short destination, invalid metadata and extreme dimensions.
