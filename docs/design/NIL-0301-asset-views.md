# NIL-0301: Bind typed asset views to checked byte ranges

**Status** Implemented January 1, 2027.

## Problem

A caller wanting a sound sample, a particular video pixel or a packed
field currently needs to calculate its offsets and then interpret each
byte separately. That can miss a change across a segment edge. The
previous range implementation also unpacked a full segment to read
a few bytes from its header.

## Decision

Pin the [shared range probe](../../nilstd/docs/design/NIL-0300-pinned-ranges.md)
and [Hivemind views](../../hive/docs/adr/0049-semantic-views.md) together.
Include the RIFF reader, AVI codec, selection API and live probe in
the Djinn source inventory, CMake dependencies and sealed SDK. Retain
the exact pre-profiler inventory. The host resolves a sample, pixel or
packed field to a span of bytes and reports each contributing HVD1 page.
Its view keeps the two most recently verified leaves. Changes write new
HVA1 archives, preserving existing pins and source files.

For replay, a fixed Hivemind program calls `hive_data_bytes` on the
selected leaves. Require every fragment to pass before printing any
of the selected bytes. The host compares the result with the approved
view and records the typed value, code generation and run. A rejection
is distinct from a valid zero or negative sample.

## Tradeoffs

The guest depends on the host for trusted roots and format semantics.
The host requires a stable file while a view is open. The supported
RIFF profiles cover integer PCM and one uncompressed 24-bit DIB video
stream. Use opaque archive operations for unsupported data. The packed
record layout is host-supplied. Replay compares edits at the same layout
and address. A format change requires resolving a fresh view.

## Verification

```sh
./djinn setup --offline
./djinn package --offline
./djinn package --all-units --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^hive[.](data-ranges|asset-views|wav-view|avi-view|data-graph|data-archive|sdk)$'
```

Run the range probe from Ny, Matrix and Hivemind in text and binary
NIL and native mode. Check the sealed CLI with a field crossing two
segments, a stale second leaf, complete rollback and a preexisting
output file. Compare a video written from image graphs with an
independent decoder, including row orientation and padding.
