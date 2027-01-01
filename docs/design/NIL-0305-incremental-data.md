# NIL-0305: Ship incremental data graph updates

**Status** Implemented January 1, 2027.

## Problem

Offline clients can follow a graph visit to its outputs. Rebuilding
all of those outputs after every edit repeats conversions and can
incorrectly attribute unchanged data to the previous run. The SDK
needs a way to reuse a value while keeping its new writer.

## Decision

Ship [Hivemind's fixed-layout planner and updater](../../hive/docs/adr/0053-incremental.md)
in the Djinn source unit, CMake build and sealed SDK library. Continue
to recognize the historical pre-profiler library inventory. Keep the
existing HVA1 framing, HVP1 mappings and visit evidence shared across
Ny, Matrix and Hivemind.

The CLI previews potential updates from a pinned recording. Only the
embedding host supplies transforms. A derived data path can stop when
the bytes needed by the next step have stayed the same. A batched
archive writer applies disjoint changes in one publication. Identical
segments retain their existing encoding. A child snapshot preserves the
old evidence and maps all new ranges to the new inputs.

## Tradeoffs

The host must know that coordinates, sizes and encoder semantics are
stable. Geometry that can move needs application logic to identify old
and new destinations. Stillwater checks this with a separate sparse
repaint against a full frame. A complete archive still has to be
verified and written, even for a single changed value. Default captures
and the live runtime incur no additional instrumentation.

## Verification

```sh
./djinn package --offline
./djinn package --all-units --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^hive[.](incremental|archive-edits|provenance|sdk)$'
```

Verify the standalone ZIP planner, identity reuse with new writers,
adjacent and intersecting dependencies, disjoint edits across segment
boundaries, malformed inputs and atomic publication. Compare the full
and incremental capture bytes. Verify that the staged library matches
a new build from the same source inventory. Use the matched Stillwater
check with `--incremental` and repeat it through the forwarding caller.
