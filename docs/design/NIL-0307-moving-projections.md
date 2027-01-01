# NIL-0307: Update moving outputs in a graph session

**Status** Implemented January 1, 2027.

## Problem

Fixed-layout recomputation can refresh a line or sample window. A moving
stroke changes which output coordinates it owns. An unchanged color can
come from a new writer. Hosts need one revision for those changes and
all related fixed tracks.

## Decision

Pin the [moving projection contract](../../hive/docs/adr/0055-moving-projections.md)
in the existing Hivemind source unit and SDK library. A host callback
provides fixed-size byte patches and the complete new set of visible
dependencies on one source. Publish the map and values atomically.
History restores both without replay. Reuse checked mappings only while
their asset names, sizes and coordinates match. Charge cached edges
against the same metadata limits.

Reuse the HVP1 format and existing session API, adding a keyword for
projections. No VM, instruction, frontend or playback change is needed.
Original fixed-target sessions and captures keep their behavior.

## Tradeoffs

Correct clipping, background restoration and visibility belong to the
host. Mappings can change on terminal outputs only. Each current map
and its retained history require additional memory. Computing visibility
is still necessary even when the final image is unchanged. The loaded
capture never supplies a callback.

## Verification

Use Djinn to build the offline SDK and all source units. Run the
`hive.data-session` and `hive.provenance` tests, including the isolated
ZIP path. Cover rebinding without changing bytes, masked moves,
metadata limits, failed batches, stale selections and frozen ownership.
Use Stillwater's background-enabled captures to compare direct and
forwarded calls with independently repainted output. Replay the ordinary
track-only example with its original pin.
