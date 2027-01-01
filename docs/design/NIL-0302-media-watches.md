# NIL-0302: Watch text and synchronized audio and video tracks

**Status** Implemented January 1, 2027.

## Problem

The current SDK can follow a scalar in a fixed layout. Unicode edits
can change a range's width and relocate later values. A displayed video
coordinate may represent samples on several planes. A rendering probe
can fire without writing anything.

## Decision

Ship the [media readers and watches](../../hive/docs/adr/0050-media-watches.md)
in the pinned Hivemind source unit and the SDK. Track all three modules
in the Djinn package, CMake dependencies and verified ZIP inventory.
Extend the selection API and CLI. Keep HVD1, HVA1 and the shared Ny,
Matrix and Hivemind range probe unchanged.

Resolve text, signed AIFF samples and native Y4M components at the host.
Require the host's approved plan and the selected leaf pins for live
replay. Report changes and moves independently. Calculate sample windows
from a rational frame rate and two tracks with the same zero origin.
Expose a checked visit fingerprint comparison for clients with external
evidence of a write, such as a record cursor and the emitted bytes.

## Tradeoffs

This avoids a codec dependency for the SDK. A separate decoder must
produce working tracks for formats such as MP4. Keep compressed bytes
under their own original root. Decoded media can have different timing
and color conventions. The SDK cannot infer an edit list, a writer or
publisher identity from the stored bytes. A changing-width text edit
may rewrite the suffix. The debugger compares completed runs.

## Verification

Build the pinned SDK and all source units through Djinn. The new tests
run without a system media player, decoder or third-party Python modules.
They exercise both byte orders, split scalars, changed lengths, complete
restoration, AIFF-C, odd plane sizes, fractional frame rates, and refusal
of stale plans. The live probes run on POSIX hosts.

```sh
./djinn setup --offline
./djinn package --offline
./djinn package --all-units --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^hive[.](text-view|aiff-view|y4m-view|media-watch|asset-views|visit-diff|sdk)$'
```

With the same SDK selected in Stillwater, run
`python3 -IB tools/check_motion.py --watch --chain`. Verify the
original and edited stroke, both final pixels and the exact restoration.
