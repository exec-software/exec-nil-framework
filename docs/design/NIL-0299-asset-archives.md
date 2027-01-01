# NIL-0299: Inspect and replay binary assets through the SDK

**Status** Implemented December 31, 2026.

## Problem

A renderer benefits from row and pixel queries. An arbitrary file may
instead contain a compressed stream, a video container, an executable
or records spanning many pages. The original HVD1 image probe could
neither select an arbitrary byte nor address an asset larger than 8 MiB.

## Decision

Ship the [HVD1 raster adapters](../../hive/docs/adr/0047-raster-roundtrip.md)
and [HVA1 archive index](../../hive/docs/adr/0048-binary-archives.md) in
the sealed SDK. Keep HVD1, graph v1 code and existing image callers
compatible. The archive module streams files up to 64 GiB through
1 MiB byte graphs. It handles whole-file recovery and range exports,
immutable replacement, index comparisons, integrity checks and live
byte replay. The image adapter supports the SDK's RGB PNG profile and
Stillwater's uncompressed 24-bit TGA layout. Use an opaque graph or
archive to preserve every container byte.

Pin [the shared byte reader](../../nilstd/docs/design/NIL-0298-pinned-bytes.md)
with the frontend. The host checks the archive index and selects one
segment. The guest receives that segment, its expected digest and an
offset local to the segment. Ny, Matrix and Hivemind call the same
function. Replay records the PID, code generation, run, expected leaf
digest, actual leaf digest and byte or rejection.

## Tradeoffs

The index proves which bytes a trusted root refers to. Trust in that
root is a separate host decision. A range read can succeed while an
unrelated segment is damaged. Use `verify` for the entire file. Exact
restoration preserves arbitrary data, including metadata and invalid
content. It makes no claim about playback, format safety or authorship.

A change writes a fresh archive. Compressed files often grow slightly.
A segment probe requires one HVD1 verification per guest call. The host
range API is more efficient for bulk reads. SDK inventory checks now
require the two new Python modules in addition to the existing profiler
inventory. The historical pre-profiler layout remains unchanged.

## Verification

```sh
./djinn setup --offline
./djinn package --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^(hive[.](data-graph|data-archive|sdk)|nilstd[.]hive)$'
```

Check all three languages on text and binary NIL and the enabled native
backend. Run the sealed CLI outside the checkout. Compare a restored
file and its digest, a patch across two segments, an independent PNG
fixture and the exact TGA bytes. Check the stale digest fails in the
same live VM that accepts the new byte and restores its old value.
