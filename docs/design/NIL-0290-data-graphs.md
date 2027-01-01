# NIL-0290 · Ship data graphs and constrained live edits

**Status** Implemented December 31, 2026.

## Problem

Stillwater overwrites a raster at the next live run. A debugger needs to
relate one displayed pixel to the bytes in a particular frame, including
shared scanlines, without decoding an executable. An operator may also
want a remote editor to adjust one bounded constant in a trusted
program while leaving every other byte fixed.

## Decision

Package the [HVD1 data graph tools](../../hive/docs/adr/0040-data-graphs.md)
inside the sealed Hivemind SDK with the Ny reader from NIL-0289.
Keep ordinary graph v1 code unchanged. A host packs or loads the separate
asset, pins its complete encoding, and can query a row, follow a logical
offset to its stored bytes, compare snapshots and export standard formats.
Use the same `nil.std.hive.data` import in all three languages.

```ny
let color = nil::std::hive::hive_data_pixel(blob, pin, x, y)
```

```matrix
value color is nil.std.hive::hive-data-pixel with blob, pin, x, y
```

```python
color = g.call("nil::std::hive::hive_data_pixel", blob, pin, x, y)
```

The caller supplies an array of bytes, a trusted lowercase SHA-256 and
zero-based coordinates. Any refusal returns −1. The probe hashes the
same bytes that it queries. The SDK replay command stages two immutable
snapshots, locks source submissions, and reruns one Hivemind program
against the checked Ny reader using new arguments at frame boundaries.

For code, allow a trusted host to [limit live edits](../../hive/docs/adr/0041-limited-live-edits.md)
to specific integer literals and ranges. Compare the entire batch to
the reviewed baseline before writing any draft. Compilation still
checks permitted changes. The [authoring API](../../hive/docs/adr/0042-checked-byte-literals.md)
exposes the import flags, named operators and checked byte literals
needed to build small reproducible probes.

## Tradeoffs

Every pin covers a whole encoding. Validate once per probe and avoid
calling it in a per-pixel rendering loop. The SDK tools use Python and
the PNG exporter also uses zlib. Reading a pinned pixel in guest code
needs neither dependency. Replay uses a POSIX live host. Older profiler
SDKs need the matching archive validator. Pre-profiler inventories retain
their historical file set.

The host owns approval. A deployed system would need a separate trust
anchor, a signed executable and asset manifest, and a version policy.
A local digest and the opt-in edit limits supply no malware verdict.
External paths, guest effects and changes outside the buffer remain
the host's responsibility.

## Verification

```sh
./djinn setup --offline
./djinn package --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^hive[.](data-graph|live-policy|graph-operators|live-buffer|live-journal|sdk)$'
```

Test the archive outside the checkout. Compare the same shared row in
three frontends in text and binary NIL, plus native when LLVM is enabled.
Recompute pins for malformed files to exercise structural validation.
Compare every output byte of the PNG fixture after decompression, then
replay an old pin, a new pin and a restore in one generation. Verify a
refused mixed batch never reaches the draft, journal or running guest.
